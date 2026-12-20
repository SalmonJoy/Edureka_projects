"""Prometheus metrics against real routes with fake dependencies and temporary SQLite."""

import asyncio
from contextlib import AsyncExitStack
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from opentelemetry.trace import NoOpTracerProvider
from prometheus_client import CollectorRegistry
from prometheus_client.parser import text_string_to_metric_families

import app as wrapper
import api_service
from metrics import ApiMetrics, MetricsMiddleware
from langGraph_PoC.clients import SubmissionUnknownError, WorkflowError
from langGraph_PoC.errors import GuardrailBlockedError, GuardrailUnavailableError
from langGraph_PoC.conversation_memory import ConversationMemory
from langGraph_PoC.tests.test_conversation_memory import FakeCollection
from langGraph_PoC.tests.test_workflow import FakeClients, TODAY, extracted, verdict
from langGraph_PoC.workflow import initial_state


class MetricsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = TemporaryDirectory(prefix="prometheus-api-test-")
        self.stack = AsyncExitStack()
        self.clients = FakeClients()
        self.clients.aclose = AsyncMock()
        self.collection = FakeCollection()
        self.clock = patch.object(api_service, "initial_state", side_effect=lambda text: initial_state(text, today=TODAY))
        self.clock.start()

        async def memory_factory(conversation_id):
            memory = ConversationMemory(SimpleNamespace(close=AsyncMock()), self.collection,
                                        conversation_id or "startup-probe")
            await memory.load()
            return memory

        self.memory_factory = memory_factory
        self.application = wrapper.create_app(
            clients_factory=lambda settings: self.clients, memory_factory=memory_factory,
            settings_factory=lambda: SimpleNamespace(), checkpoint_path=Path(self.temp.name) / "state.sqlite",
            tracer_provider=NoOpTracerProvider(), openinference_enabled=False,
        )
        await self.stack.enter_async_context(self.application.router.lifespan_context(self.application))
        self.http = await self.stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.application, raise_app_exceptions=False), base_url="http://test",
        ))
        self.metrics = self.application.state.metrics

    async def asyncTearDown(self):
        await self.stack.aclose()
        self.clock.stop()
        self.temp.cleanup()

    def value(self, name, **labels):
        return self.metrics.registry.get_sample_value(name, labels) or 0

    async def start(self, **overrides):
        body = {"request": "Family vacation"}
        body.update(overrides)
        response = await self.http.post("/workflows", json=body)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    async def answer(self, state, value):
        return await self.http.post(f"/workflows/{state['thread_id']}/resume", json={
            "prompt_id": state["interrupt"]["prompt_id"], "answer": value,
        })

    async def test_scrape_content_type_no_redirect_and_no_scrape_metrics(self):
        before = self.metrics.registry.get_sample_value("leave_api_active_requests")
        response = await self.http.get("/metrics")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.history)
        self.assertTrue(response.headers["content-type"].startswith("text/plain"))
        self.assertIn("# TYPE leave_api_active_requests gauge", response.text)
        self.assertIn("# TYPE leave_workflows_completed_total counter", response.text)
        await self.http.get("/metrics")
        self.assertEqual(self.value("leave_api_active_requests"), before)
        self.assertEqual(list(self.metrics.requests.collect())[0].samples, [])
        schema = (await self.http.get("/openapi.json")).json()
        self.assertNotIn("/metrics", schema["paths"])

    async def test_request_labels_never_include_ids_or_raw_unknown_paths(self):
        for identifier in ("private-thread-one", "private-thread-two"):
            self.assertEqual((await self.http.get(f"/workflows/{identifier}")).status_code, 404)
            self.assertEqual((await self.http.get(f"/unknown/{identifier}")).status_code, 404)
        await self.http.request("CUSTOM", "/unknown/private-thread-three")
        self.assertEqual(self.value("leave_api_requests_total", method="GET", route="/workflows/{thread_id}", status_code="404"), 2)
        self.assertEqual(self.value("leave_api_requests_total", method="GET", route="unmatched", status_code="404"), 2)
        self.assertEqual(self.value("leave_api_requests_total", method="OTHER", route="unmatched", status_code="404"), 1)
        text = (await self.http.get("/metrics")).text
        self.assertNotIn("private-thread", text)
        self.assertNotIn("employee_id", text)
        for family in text_string_to_metric_families(text):
            for sample in family.samples:
                self.assertLessEqual(set(sample.labels), {"method", "route", "status_code", "operation", "status", "le"})

    async def test_execution_histogram_excludes_idle_time_and_read_only_get(self):
        with patch("metrics.perf_counter", side_effect=[10, 10.25, 1000, 1000.75]):
            state = await self.start()
            await self.http.get(f"/workflows/{state['thread_id']}")
            response = await self.answer(state, False)
        self.assertEqual(response.json()["status"], "cancelled")
        self.assertEqual(self.value("leave_workflow_duration_seconds_count", operation="start", status="awaiting_confirmation"), 1)
        self.assertEqual(self.value("leave_workflow_duration_seconds_sum", operation="start", status="awaiting_confirmation"), 0.25)
        self.assertEqual(self.value("leave_workflow_duration_seconds_sum", operation="resume", status="cancelled"), 0.75)
        self.assertEqual(self.value("leave_workflow_duration_seconds_bucket", operation="resume", status="cancelled", le="1.0"), 1)
        self.assertEqual(self.value("leave_workflow_duration_seconds_bucket", operation="resume", status="cancelled", le="0.5"), 0)
        self.assertEqual(self.value("leave_workflow_duration_seconds_bucket", operation="resume", status="cancelled", le="+Inf"), 1)

    async def test_ineligibility_is_business_outcome_not_technical_failure(self):
        self.clients.policy_verdict = verdict(eligible=False, reasons=["Insufficient notice."])
        state = await self.start()
        self.assertEqual(state["status"], "ineligible")
        self.assertEqual(self.value("leave_workflow_ineligible_total"), 1)
        self.assertEqual(self.value("leave_workflows_completed_total", status="ineligible"), 1)
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="start"), 0)
        await self.http.get(f"/workflows/{state['thread_id']}")
        await self.http.post(f"/workflows/{state['thread_id']}/resume", json={})
        self.assertEqual(self.value("leave_workflow_ineligible_total"), 1)

    async def test_dependency_failures_count_once_even_if_both_parallel_branches_fail(self):
        self.clients.employee_error = WorkflowError("Employee service unavailable")
        self.clients.policy_error = WorkflowError("Policy service unavailable")
        state = await self.start()
        self.assertEqual(state["status"], "error")
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="start"), 1)
        self.assertEqual(self.value("leave_workflows_completed_total", status="error"), 1)
        await self.http.get(f"/workflows/{state['thread_id']}")
        await self.http.post(f"/workflows/{state['thread_id']}/resume", json={})
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="resume"), 0)
        self.assertEqual(self.value("leave_workflows_completed_total", status="error"), 1)

    async def test_security_block_is_separate_from_technical_errors_and_business_ineligibility(self):
        self.clients.extractions = [GuardrailBlockedError("extraction_input")]
        state = await self.start()
        self.assertEqual(state["status"], "error")
        self.assertEqual(self.value("leave_guardrail_blocks_total", stage="extraction_input"), 1)
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="start"), 0)
        self.assertEqual(self.value("leave_workflow_ineligible_total"), 0)
        await self.http.get(f"/workflows/{state['thread_id']}")
        await self.http.post(f"/workflows/{state['thread_id']}/resume", json={})
        self.assertEqual(self.value("leave_guardrail_blocks_total", stage="extraction_input"), 1)

    async def test_unavailable_guard_is_a_technical_failure(self):
        self.clients.extractions = [GuardrailUnavailableError()]
        state = await self.start()
        self.assertEqual(state["status"], "error")
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="start"), 1)
        self.assertEqual(self.value("leave_workflow_ineligible_total"), 0)

    async def test_fallback_error_counts_without_changing_business_outcome(self):
        self.clients.policy_verdict = verdict(eligible=False, reasons=["Insufficient notice."])
        self.clients.explain_error = WorkflowError("Explanation model unavailable")
        state = await self.start()
        self.assertEqual(state["status"], "ineligible")
        self.assertEqual(self.value("leave_workflow_ineligible_total"), 1)
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="start"), 1)

    async def test_submitted_completion_and_success_message_fallback(self):
        state = await self.start()
        self.clients.success_error = WorkflowError("Receipt model unavailable")
        response = await self.answer(state, True)
        self.assertEqual(response.json()["status"], "submitted")
        self.assertEqual(self.value("leave_workflows_completed_total", status="submitted"), 1)
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="resume"), 1)
        await self.http.post(f"/workflows/{state['thread_id']}/resume", json={})
        self.assertEqual(self.value("leave_workflows_completed_total", status="submitted"), 1)
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="resume"), 1)

    async def test_saved_receipt_warning_is_error_but_does_not_duplicate_completion(self):
        state = await self.start()
        self.collection.fail_message = lambda message: "submitted for" in message["data"]["content"]
        response = await self.answer(state, True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "submitted")
        self.assertTrue(response.json()["warnings"])
        self.assertEqual(self.value("leave_workflows_completed_total", status="submitted"), 1)
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="resume"), 1)
        self.collection.fail_message = lambda message: False
        await self.http.post(f"/workflows/{state['thread_id']}/resume", json={})
        self.assertEqual(self.value("leave_workflows_completed_total", status="submitted"), 1)

    async def test_ambiguous_submission_is_technical_and_not_recounted_on_recovery(self):
        state = await self.start()
        self.clients.submit_error = SubmissionUnknownError("Unknown receipt")
        response = await self.answer(state, True)
        self.assertEqual(response.json()["status"], "submission_unknown")
        self.assertEqual(self.value("leave_workflows_completed_total", status="submission_unknown"), 1)
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="resume"), 1)
        await self.http.post(f"/workflows/{state['thread_id']}/resume", json={})
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="resume"), 1)
        self.assertEqual(len(self.clients.submissions), 1)

    async def test_cancellation_is_counted_once_and_expected_errors_are_not_technical(self):
        state = await self.start()
        path = f"/workflows/{state['thread_id']}/cancel"
        self.assertEqual((await self.http.post(path)).json()["status"], "cancelled")
        await self.http.post(path)
        await self.http.get(f"/workflows/{state['thread_id']}")
        await self.http.post(f"/workflows/{state['thread_id']}/resume", json={})
        self.assertEqual(self.value("leave_workflows_completed_total", status="cancelled"), 1)
        await self.http.post("/workflows", json={})
        await self.http.post("/workflows/missing/resume", json={})
        await self.http.post(f"/workflows/{state['thread_id']}/resume", json={
            "prompt_id": "stale", "answer": False,
        })
        self.assertTrue(all(sample.value == 0 for sample in self.metrics.errors.collect()[0].samples
                            if sample.name.endswith("_total")))
        self.assertEqual(self.value("leave_workflow_duration_seconds_count", operation="resume", status="rejected"), 2)

    async def test_restarted_app_does_not_backfill_completed_workflows(self):
        state = await self.start()
        self.assertEqual((await self.answer(state, True)).json()["status"], "submitted")
        await self.stack.aclose()
        application = wrapper.create_app(
            clients_factory=lambda settings: self.clients, memory_factory=self.memory_factory,
            settings_factory=lambda: SimpleNamespace(), checkpoint_path=Path(self.temp.name) / "state.sqlite",
            tracer_provider=NoOpTracerProvider(), openinference_enabled=False,
        )
        await self.stack.enter_async_context(application.router.lifespan_context(application))
        http = await self.stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application), base_url="http://test",
        ))
        self.assertEqual((await http.get(f"/workflows/{state['thread_id']}")).json()["status"], "submitted")
        self.assertEqual((await http.post(f"/workflows/{state['thread_id']}/resume", json={})).json()["status"], "submitted")
        self.assertEqual(application.state.metrics.registry.get_sample_value(
            "leave_workflows_completed_total", {"status": "submitted"},
        ), 0)

    async def test_storage_503_and_unhandled_500_leave_active_gauge_at_zero(self):
        service = self.application.state.workflow_service
        with patch.object(service.graph, "aget_state", side_effect=sqlite3.OperationalError("private error")):
            response = await self.http.get("/workflows/example")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="get"), 1)
        with patch.object(service, "start", side_effect=RuntimeError("unexpected")):
            response = await self.http.post("/workflows", json={"request": "Vacation"})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="start"), 1)
        self.assertEqual(self.value("leave_api_active_requests"), 0)
        self.assertEqual(self.value("leave_workflow_duration_seconds_count", operation="start", status="technical_error"), 1)

    async def test_active_gauge_covers_concurrent_requests_and_excludes_scrape(self):
        both_started, release = asyncio.Event(), asyncio.Event()
        started = 0

        async def extraction(context):
            nonlocal started
            started += 1
            if started == 2:
                both_started.set()
            await release.wait()
            return extracted()

        self.clients.extract_request = extraction
        tasks = [asyncio.create_task(self.http.post("/workflows", json={
            "request": "Vacation", "conversation_id": f"private-conversation-{index}",
        })) for index in range(2)]
        try:
            await asyncio.wait_for(both_started.wait(), 5)
            response = await self.http.get("/metrics")
            self.assertIn("leave_api_active_requests 2.0", response.text)
            self.assertEqual(self.value("leave_api_active_requests"), 2)
        finally:
            release.set()
            results = await asyncio.gather(*tasks)
        self.assertTrue(all(response.status_code == 201 for response in results))
        self.assertEqual(self.value("leave_api_active_requests"), 0)
        self.assertEqual(self.value("leave_api_requests_total", method="POST", route="/workflows", status_code="201"), 2)

    async def test_concurrent_duplicate_submission_counts_completion_once(self):
        state = await self.start()
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.clients.submit_leave

        async def submit(employee, leave):
            entered.set()
            await release.wait()
            return await original(employee, leave)

        self.clients.submit_leave = submit
        task = asyncio.create_task(self.answer(state, True))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            self.assertEqual((await self.answer(state, True)).status_code, 409)
        finally:
            release.set()
            result = await task
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.value("leave_workflows_completed_total", status="submitted"), 1)
        self.assertEqual(self.value("leave_api_technical_errors_total", operation="resume"), 0)


class MetricsIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_registry_is_per_app_and_injectable(self):
        first = wrapper.create_app(tracer_provider=NoOpTracerProvider(), openinference_enabled=False)
        registry = CollectorRegistry()
        second = wrapper.create_app(metrics_registry=registry, tracer_provider=NoOpTracerProvider(), openinference_enabled=False)
        self.assertIs(second.state.metrics.registry, registry)
        self.assertIsNot(first.state.metrics.registry, registry)
        first.state.metrics.completed.labels("submitted").inc()
        self.assertEqual(registry.get_sample_value("leave_workflows_completed_total", {"status": "submitted"}), 0)

    async def test_cancelled_request_cleans_up_gauge_without_technical_error(self):
        entered = asyncio.Event()

        async def app(scope, receive, send):
            entered.set()
            await asyncio.Event().wait()

        metrics = ApiMetrics()
        task = asyncio.create_task(MetricsMiddleware(app, metrics)(
            {"type": "http", "method": "GET", "path": "/wait"}, AsyncMock(), AsyncMock(),
        ))
        await asyncio.wait_for(entered.wait(), 2)
        self.assertEqual(metrics.registry.get_sample_value("leave_api_active_requests"), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(metrics.registry.get_sample_value("leave_api_active_requests"), 0)
        self.assertEqual(metrics.registry.get_sample_value("leave_api_technical_errors_total", {"operation": "other"}), 0)


if __name__ == "__main__":
    unittest.main()
