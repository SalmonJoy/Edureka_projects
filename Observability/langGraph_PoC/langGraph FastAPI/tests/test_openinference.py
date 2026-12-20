"""Real graph/model instrumentation, fake storage, and sanitized in-memory export."""

from contextlib import AsyncExitStack
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from openinference.instrumentation.langchain import LangChainInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, Status, StatusCode

import app as wrapper
import api_service
import telemetry
from langGraph_PoC.clients import WorkflowClients
from langGraph_PoC.config import Settings
from langGraph_PoC.tests.safety_helpers import AllowGuardrails
from langGraph_PoC.safety import WorkflowGuardrails
from langGraph_PoC.conversation_memory import ConversationMemory, ConversationStorageError
from langGraph_PoC.tests.test_conversation_memory import FakeCollection
from langGraph_PoC.tests.test_workflow import FakeClients, TODAY, extracted, verdict
from langGraph_PoC.workflow import initial_state


class StubChatModel(BaseChatModel):
    replies: list[str]
    calls: int = 0

    @property
    def _llm_type(self):
        return "openrouter-test"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        content = self.replies[self.calls]
        self.calls += 1
        if content == "RAISE":
            raise RuntimeError("model-test-secret provider unavailable")
        message = AIMessage(content=content, usage_metadata={
            "input_tokens": 11, "output_tokens": 7, "total_tokens": 18,
        }, additional_kwargs={"reasoning_content": "private reasoning"})
        return ChatResult(generations=[ChatGeneration(message=message)], llm_output={
            "model_name": "openai/gpt-oss-20b",
            "token_usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        })


class OpenInferenceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.environment = patch.dict(os.environ, {
            "OTEL_SDK_DISABLED": "false", "OPENINFERENCE_ENABLED": "true",
            "OPENINFERENCE_HIDE_INPUTS": "false", "OPENINFERENCE_HIDE_OUTPUTS": "false",
        })
        self.environment.start()
        self.temp = TemporaryDirectory(prefix="openinference-test-")
        self.stack = AsyncExitStack()
        self.exporter = InMemorySpanExporter()
        self.provider = TracerProvider(shutdown_on_exit=False)
        self.provider.add_span_processor(SimpleSpanProcessor(telemetry.RedactingSpanExporter(
            self.exporter, secrets=["model-test-secret"],
        )))
        self.model = StubChatModel(replies=[extracted().model_dump_json(), verdict().model_dump_json()])
        self.model_clients = WorkflowClients(Settings(openrouter_api_key="model-test-secret"), model=self.model, guardrails=AllowGuardrails())
        self.clients = FakeClients()
        self.clients.extract_request = self.model_clients.extract_request
        self.clients.assess_eligibility = self.model_clients.assess_eligibility
        self.clients.aclose = self.model_clients.aclose
        self.collection = FakeCollection()
        self.clock = patch.object(api_service, "initial_state", side_effect=lambda text: initial_state(text, today=TODAY))
        self.clock.start()

    async def asyncTearDown(self):
        await self.stack.aclose()
        await self.model_clients.aclose()
        self.provider.shutdown()
        self.clock.stop()
        self.environment.stop()
        self.temp.cleanup()

    def make_app(self, **overrides):
        async def memory_factory(conversation_id):
            memory = ConversationMemory(SimpleNamespace(close=AsyncMock()), self.collection,
                                        conversation_id or "startup-probe")
            await memory.load()
            return memory

        options = dict(
            clients_factory=lambda settings: self.clients, settings_factory=lambda: SimpleNamespace(),
            memory_factory=memory_factory, checkpoint_path=Path(self.temp.name) / "state.sqlite",
            tracer_provider=self.provider,
        )
        options.update(overrides)
        return wrapper.create_app(**options)

    async def open(self, application):
        await self.stack.enter_async_context(application.router.lifespan_context(application))
        return await self.stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application), base_url="http://test",
        ))

    async def start(self, http, trace_id=None):
        trace_id = trace_id or uuid4().hex
        response = await http.post("/workflows", json={"request": "Family vacation November 10-12"},
                                   headers={"traceparent": f"00-{trace_id}-1234567890abcdef-01"})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json(), int(trace_id, 16)

    async def test_http_graph_llm_waterfall_and_metadata_with_langsmith(self):
        from langsmith import Client
        from langGraph_PoC import tracing

        sdk = MagicMock(spec=Client)
        http = await self.open(self.make_app())
        with patch.object(tracing, "_client", sdk), patch.object(tracing, "_project", "test-project"):
            state, trace_id = await self.start(http)
            tracing.flush_traces()
        self.assertEqual(state["status"], "awaiting_confirmation")
        spans = self.exporter.get_finished_spans()
        self.assertTrue(all(span.context.trace_id == trace_id for span in spans))

        server, = [span for span in spans if span.kind == SpanKind.SERVER]
        by_id = {span.context.span_id: span for span in spans}
        for span in spans:
            if span is not server:
                self.assertIn(span.parent.span_id, by_id, span.name)
        graph, = [s for s in spans if s.name == "LangGraph"]
        self.assertEqual(graph.parent.span_id, server.context.span_id)
        llms = [s for s in spans if s.attributes.get("openinference.span.kind") == "LLM"]
        self.assertEqual(len(llms), 2)
        self.assertTrue(all(s.attributes["llm.model_name"] == "openai/gpt-oss-20b" for s in llms))
        self.assertTrue(all(s.attributes["llm.token_count.total"] == 18 for s in llms))
        self.assertTrue(all(s.attributes.get("input.value") and s.attributes.get("output.value") for s in llms))
        self.assertTrue(all("llm.invocation_parameters" not in s.attributes for s in llms))
        metadata = json.loads(graph.attributes["metadata"])
        self.assertEqual(metadata["thread_id"], state["thread_id"])
        self.assertEqual(metadata["conversation_id"], state["conversation_id"])
        self.assertEqual(graph.attributes["session.id"], state["conversation_id"])
        self.assertIn("fetch_employee", {s.name for s in spans})
        self.assertIn("fetch_policies", {s.name for s in spans})
        payload = json.dumps([dict(s.attributes) for s in spans])
        self.assertNotIn("private reasoning", payload)
        self.assertTrue(sdk.create_run.called)
        self.assertEqual(self.clients.submissions, [])
        calls = self.model.calls
        self.exporter.clear()
        self.assertEqual((await http.get(f"/workflows/{state['thread_id']}")).status_code, 200)
        self.assertEqual(self.model.calls, calls)
        self.assertEqual(len(self.exporter.get_finished_spans()), 1)

    async def test_nemo_checks_share_the_http_trace_and_redact_model_credentials(self):
        self.model.replies = ["no", extracted().model_dump_json(), "no", "no", verdict().model_dump_json(), "no"]
        self.model_clients.guardrails = WorkflowGuardrails()
        http = await self.open(self.make_app())
        state, trace_id = await self.start(http)
        self.assertEqual(state["status"], "awaiting_confirmation")
        self.assertEqual(self.model.calls, 6)
        spans = self.exporter.get_finished_spans()
        self.assertTrue(all(span.context.trace_id == trace_id for span in spans))
        exported = str([span.attributes for span in spans])
        self.assertNotIn("model-test-secret", exported)
        self.assertNotIn("private reasoning", exported)

    async def test_clarification_resume_and_decline_use_separate_http_traces(self):
        self.model.replies = [extracted(reason=None).model_dump_json(), extracted().model_dump_json(),
                              verdict().model_dump_json()]
        http = await self.open(self.make_app())
        state, first_trace = await self.start(http)
        self.assertEqual(state["interrupt"]["kind"], "clarification")
        self.exporter.clear()
        second_trace = uuid4().hex
        response = await http.post(f"/workflows/{state['thread_id']}/resume", json={
            "prompt_id": state["interrupt"]["prompt_id"], "answer": "Family vacation",
        }, headers={"traceparent": f"00-{second_trace}-1234567890abcdef-01"})
        self.assertEqual(response.status_code, 200)
        confirmation = response.json()
        self.assertEqual(confirmation["interrupt"]["kind"], "confirmation")
        spans = self.exporter.get_finished_spans()
        self.assertTrue(all(s.context.trace_id == int(second_trace, 16) != first_trace for s in spans))
        self.assertEqual(len([s for s in spans if s.attributes.get("openinference.span.kind") == "LLM"]), 2)
        response = await http.post(f"/workflows/{state['thread_id']}/resume", json={
            "prompt_id": confirmation["interrupt"]["prompt_id"], "answer": False,
        })
        self.assertEqual(response.json()["status"], "cancelled")
        self.assertEqual(self.clients.submissions, [])
        self.assertEqual(len(LangChainInstrumentor()._tracer._spans_by_run), 0)

    async def test_cancellation_does_not_call_model(self):
        http = await self.open(self.make_app())
        state, _ = await self.start(http)
        calls = self.model.calls
        response = await http.post(f"/workflows/{state['thread_id']}/cancel")
        self.assertEqual(response.json()["status"], "cancelled")
        self.assertEqual(self.model.calls, calls)
        self.assertEqual(self.clients.submissions, [])

    async def test_model_failure_is_recorded_without_secret(self):
        self.model.replies = ["RAISE"]
        http = await self.open(self.make_app())
        state, _ = await self.start(http)
        self.assertEqual(state["status"], "error")
        llm, = [s for s in self.exporter.get_finished_spans()
                 if s.attributes.get("openinference.span.kind") == "LLM"]
        self.assertEqual(llm.status.status_code, StatusCode.ERROR)
        self.assertTrue(llm.events)
        self.assertNotIn("model-test-secret", llm.to_json())

    async def test_disabled_inference_keeps_http_tracing(self):
        with patch.dict(os.environ, {"OPENINFERENCE_ENABLED": "false"}):
            http = await self.open(self.make_app())
        await self.start(http)
        self.assertEqual(len(self.exporter.get_finished_spans()), 1)
        self.assertFalse(LangChainInstrumentor().is_instrumented_by_opentelemetry)

    async def test_input_and_output_hiding(self):
        with patch.dict(os.environ, {"OPENINFERENCE_HIDE_INPUTS": "true", "OPENINFERENCE_HIDE_OUTPUTS": "true"}):
            http = await self.open(self.make_app())
        await self.start(http)
        llms = [s for s in self.exporter.get_finished_spans()
                if s.attributes.get("openinference.span.kind") == "LLM"]
        self.assertEqual(len(llms), 2)
        for span in llms:
            self.assertNotIn("family vacation", span.to_json().lower())
            self.assertEqual(span.attributes["llm.token_count.total"], 18)

    async def test_failed_startup_uninstruments(self):
        with self.assertRaisesRegex(RuntimeError, "initialization/storage failed"):
            await self.open(self.make_app(memory_factory=AsyncMock(
                side_effect=ConversationStorageError("test failure"),
            )))
        self.assertFalse(LangChainInstrumentor().is_instrumented_by_opentelemetry)
        self.assertEqual(telemetry._inference_users, 0)

    async def test_initialization_failure_preserves_http(self):
        with patch.object(LangChainInstrumentor, "instrument", side_effect=RuntimeError("setup failure")):
            with self.assertLogs("telemetry", level="WARNING"):
                http = await self.open(self.make_app())
        self.assertEqual((await http.get("/openapi.json")).status_code, 200)
        self.assertEqual(len(self.exporter.get_finished_spans()), 1)

    async def test_conflicting_app_keeps_http_spans_and_does_not_leak_ai_spans(self):
        other_exporter = InMemorySpanExporter()
        other_provider = TracerProvider(shutdown_on_exit=False)
        other_provider.add_span_processor(SimpleSpanProcessor(other_exporter))
        self.model.replies *= 2
        try:
            first = await self.open(self.make_app())
            with self.assertLogs("telemetry", level="WARNING"):
                second = await self.open(self.make_app(
                    tracer_provider=other_provider,
                    checkpoint_path=Path(self.temp.name) / "second.sqlite",
                ))
            await self.start(second)
            self.assertEqual(len(self.exporter.get_finished_spans()), 0)
            self.assertEqual(len(other_exporter.get_finished_spans()), 1)
            self.assertEqual(other_exporter.get_finished_spans()[0].kind, SpanKind.SERVER)
            await self.start(first)
            self.assertEqual(len([s for s in self.exporter.get_finished_spans()
                                  if s.attributes.get("openinference.span.kind") == "LLM"]), 2)
        finally:
            await self.stack.aclose()
            other_provider.shutdown()


class InstrumentorOwnershipTests(unittest.TestCase):
    def test_leases_share_only_the_same_provider_and_cleanup_once(self):
        first = TracerProvider(shutdown_on_exit=False)
        second = TracerProvider(shutdown_on_exit=False)
        try:
            with telemetry.openinference_tracing(first) as active:
                self.assertTrue(active)
                tracer = LangChainInstrumentor()._tracer
                with telemetry.openinference_tracing(first) as shared:
                    self.assertTrue(shared)
                    self.assertEqual(telemetry._inference_users, 2)
                with self.assertLogs("telemetry", level="WARNING"):
                    with telemetry.openinference_tracing(second) as conflicting:
                        self.assertFalse(conflicting)
                self.assertIs(LangChainInstrumentor()._tracer, tracer)
            self.assertFalse(LangChainInstrumentor().is_instrumented_by_opentelemetry)
        finally:
            first.shutdown()
            second.shutdown()

    def test_sdk_disabled_skips_inference(self):
        with patch.dict(os.environ, {"OTEL_SDK_DISABLED": "true"}):
            with telemetry.openinference_tracing(object(), enabled=True) as active:
                self.assertFalse(active)


class ExportRedactionTests(unittest.TestCase):
    def test_secrets_json_reasoning_exceptions_and_immutability(self):
        raw = InMemorySpanExporter()
        provider = TracerProvider(shutdown_on_exit=False)
        provider.add_span_processor(SimpleSpanProcessor(raw))
        try:
            with provider.get_tracer("test").start_as_current_span("test") as span:
                span.set_attributes({
                    "input.value": json.dumps({"request": "Family vacation", "api_key": "unknown secret",
                                               "messages": [{"reasoning_details": "private reasoning"}]}),
                    "output.value": "Answer containing model-test-secret",
                    "headers.authorization": "unknown auth value",
                })
                span.add_event("exception", {"exception.message": "Bearer unknown-token model-test-secret"})
                span.set_status(Status(StatusCode.ERROR, "model-test-secret"))
            original, = raw.get_finished_spans()
            clean = InMemorySpanExporter()
            exporter = telemetry.RedactingSpanExporter(clean, secrets=["model-test-secret"])
            self.assertEqual(exporter.export([original]), SpanExportResult.SUCCESS)
            sanitized, = clean.get_finished_spans()
            for value in ("unknown secret", "private reasoning", "model-test-secret", "unknown-token", "unknown auth value"):
                self.assertNotIn(value, sanitized.to_json())
            self.assertIn("Family vacation", sanitized.to_json())
            self.assertIn("model-test-secret", original.to_json())
            self.assertEqual(sanitized.context, original.context)
        finally:
            provider.shutdown()

    def test_sanitization_failure_drops_batch(self):
        wrapped = MagicMock()
        exporter = telemetry.RedactingSpanExporter(wrapped, secrets=[])
        with self.assertLogs("telemetry", level="WARNING"):
            self.assertEqual(exporter.export([object()]), SpanExportResult.FAILURE)
        wrapped.export.assert_not_called()


if __name__ == "__main__":
    unittest.main()
