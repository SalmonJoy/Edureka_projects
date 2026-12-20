"""Real request spans with fake workflow services and no network exporters."""

import asyncio
from contextlib import AsyncExitStack
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON, ParentBased
from opentelemetry.trace import SpanKind, StatusCode

import app as wrapper
import telemetry
from langGraph_PoC.conversation_memory import ConversationMemory, ConversationStorageError
from langGraph_PoC.tests.test_conversation_memory import FakeCollection
from langGraph_PoC.tests.test_workflow import FakeClients


class TelemetryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.environment = patch.dict(os.environ, {"OTEL_SDK_DISABLED": "false"})
        self.environment.start()
        self.temp = TemporaryDirectory(prefix="otel-fastapi-test-")
        self.stack = AsyncExitStack()
        self.clients = FakeClients()
        self.clients.aclose = AsyncMock()
        self.collection = FakeCollection()
        self.exporter = InMemorySpanExporter()
        self.provider = TracerProvider(
            resource=Resource.create({"service.name": "request-test"}),
            sampler=ParentBased(ALWAYS_ON), shutdown_on_exit=False,
        )
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))

    async def asyncTearDown(self):
        await self.stack.aclose()
        self.provider.shutdown()
        self.temp.cleanup()
        self.environment.stop()

    def make_app(self, **overrides):
        async def memory_factory(conversation_id):
            return ConversationMemory(
                SimpleNamespace(close=AsyncMock()), self.collection,
                conversation_id or "startup-probe",
            )

        options = dict(
            clients_factory=lambda settings: self.clients,
            settings_factory=lambda: SimpleNamespace(), memory_factory=memory_factory,
            checkpoint_path=Path(self.temp.name) / "state.sqlite",
            tracer_provider=self.provider,
            openinference_enabled=False,
        )
        options.update(overrides)
        return wrapper.create_app(**options)

    async def open(self, application):
        await self.stack.enter_async_context(application.router.lifespan_context(application))
        return await self.stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application, raise_app_exceptions=False),
            base_url="http://test",
        ))

    async def test_success_validation_and_not_found_have_one_server_span_each(self):
        http = await self.open(self.make_app())
        self.assertEqual((await http.get("/openapi.json")).status_code, 200)
        self.assertEqual((await http.post("/workflows", json={})).status_code, 422)
        self.assertEqual((await http.get("/workflows/missing")).status_code, 404)
        spans = self.exporter.get_finished_spans()
        self.assertEqual(len(spans), 3)
        self.assertTrue(all(span.kind == SpanKind.SERVER for span in spans))
        self.assertEqual([s.attributes["http.status_code"] for s in spans], [200, 422, 404])
        self.assertEqual(spans[-1].attributes["http.route"], "/workflows/{thread_id}")
        self.assertTrue(all(s.end_time >= s.start_time for s in spans))
        self.assertEqual(self.clients.submissions, [])

    async def test_unhandled_error_is_recorded_and_stays_http_500(self):
        application = self.make_app()
        http = await self.open(application)
        with patch.object(application.state.workflow_service, "get", side_effect=RuntimeError("test failure")):
            response = await http.get("/workflows/example")
        self.assertEqual(response.status_code, 500)
        span, = self.exporter.get_finished_spans()
        self.assertEqual(span.status.status_code, StatusCode.ERROR)
        self.assertEqual(span.attributes["http.status_code"], 500)
        self.assertTrue(any(event.name == "exception" for event in span.events))

    async def test_incoming_trace_context_and_unsampled_parent(self):
        http = await self.open(self.make_app())
        trace_id = "1234567890abcdef1234567890abcdef"
        parent_id = "1234567890abcdef"
        await http.get("/openapi.json", headers={"traceparent": f"00-{trace_id}-{parent_id}-01"})
        span, = self.exporter.get_finished_spans()
        self.assertEqual(span.context.trace_id, int(trace_id, 16))
        self.assertEqual(span.parent.span_id, int(parent_id, 16))
        await http.get("/openapi.json", headers={"traceparent": f"00-{trace_id}-{parent_id}-00"})
        self.assertEqual(len(self.exporter.get_finished_spans()), 1)

    async def test_headers_and_request_body_are_not_captured(self):
        http = await self.open(self.make_app())
        await http.post("/workflows", json={"private": "body-secret"},
                        headers={"Authorization": "Bearer header-secret"})
        span, = self.exporter.get_finished_spans()
        self.assertNotIn("body-secret", str(span.attributes))
        self.assertNotIn("header-secret", str(span.attributes))
        self.assertFalse(any(key.startswith("http.request.header") for key in span.attributes))

    async def test_disabled_tracing_preserves_responses(self):
        with patch.dict(os.environ, {"OTEL_SDK_DISABLED": "true"}):
            application = self.make_app()
        http = await self.open(application)
        self.assertEqual((await http.get("/openapi.json")).status_code, 200)
        self.assertEqual(self.exporter.get_finished_spans(), ())
        self.assertIsNone(application.state.owned_tracer_provider)

    async def test_multiple_apps_keep_providers_isolated_and_caller_owned(self):
        second_exporter = InMemorySpanExporter()
        second_provider = TracerProvider(shutdown_on_exit=False)
        second_provider.add_span_processor(SimpleSpanProcessor(second_exporter))
        try:
            first = await self.open(self.make_app())
            second = await self.open(self.make_app(tracer_provider=second_provider))
            await first.get("/openapi.json")
            await second.get("/docs")
            self.assertEqual(len(self.exporter.get_finished_spans()), 1)
            self.assertEqual(len(second_exporter.get_finished_spans()), 1)
            await self.stack.aclose()
            # The app must not shut down a provider supplied by its caller.
            with second_provider.get_tracer("test").start_as_current_span("still usable"):
                pass
            self.assertEqual(len(second_exporter.get_finished_spans()), 2)
        finally:
            second_provider.shutdown()

    async def test_owned_provider_defaults_overrides_and_shutdown_flush(self):
        exporter = InMemorySpanExporter()
        with patch.dict(os.environ, {"OTEL_SERVICE_NAME": "custom-api",
                                    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://localhost:4318/v1/traces"}):
            with patch.object(telemetry, "OTLPSpanExporter", return_value=exporter) as factory:
                application = self.make_app(tracer_provider=None)
        factory.assert_called_once_with(endpoint="http://localhost:4318/v1/traces", timeout=2)
        http = await self.open(application)
        await http.get("/openapi.json")
        await self.stack.aclose()
        span, = exporter.get_finished_spans()
        self.assertEqual(span.resource.attributes["service.name"], "custom-api")

    async def test_owned_provider_closes_after_startup_failure(self):
        provider = Mock()
        with patch.object(wrapper, "instrument_requests", return_value=provider):
            application = self.make_app(memory_factory=AsyncMock(
                side_effect=ConversationStorageError("test storage failure"),
            ))
        with self.assertRaisesRegex(RuntimeError, "initialization/storage failed"):
            await self.open(application)
        provider.force_flush.assert_called_once_with(timeout_millis=3000)
        provider.shutdown.assert_called_once_with()

    async def test_exporter_failure_does_not_fail_request(self):
        class BrokenExporter(SpanExporter):
            def export(self, spans):
                raise RuntimeError("test exporter unavailable")

        provider = TracerProvider(shutdown_on_exit=False)
        provider.add_span_processor(BatchSpanProcessor(BrokenExporter()))
        try:
            http = await self.open(self.make_app(tracer_provider=provider))
            response = await http.get("/openapi.json")
            self.assertEqual(response.status_code, 200)
            with self.assertLogs("opentelemetry", level="ERROR"):
                await asyncio.to_thread(provider.force_flush)
        finally:
            provider.shutdown()


if __name__ == "__main__":
    unittest.main()
