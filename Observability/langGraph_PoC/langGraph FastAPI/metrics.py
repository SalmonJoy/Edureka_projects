"""App-scoped Prometheus metrics with bounded labels and request-local error tracking."""

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from langGraph_PoC.errors import GuardrailBlockedError
from langGraph_PoC.safety import STAGES


TERMINAL_STATUSES = frozenset({"submitted", "ineligible", "cancelled", "error", "submission_unknown"})
WORKFLOW_STATUSES = TERMINAL_STATUSES | {"understanding", "clarifying", "ready", "awaiting_confirmation", "confirmed"}
OPERATIONS = frozenset({"start", "resume", "cancel", "get", "other"})
DURATION_BUCKETS = (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600, float("inf"))
ROUTE_OPERATIONS = {
    ("POST", "/workflows"): "start",
    ("GET", "/workflows/{thread_id}"): "get",
    ("POST", "/workflows/{thread_id}/resume"): "resume",
    ("POST", "/workflows/{thread_id}/cancel"): "cancel",
}


@dataclass
class RequestObservation:
    technical_error: bool = False
    completion_recorded: bool = False


_observation = ContextVar("metrics_request_observation", default=None)


def technical_failure() -> None:
    observation = _observation.get()
    if observation is not None:
        observation.technical_error = True


class MetricsClients:
    """Observe failed dependency calls even when the workflow uses a fallback."""

    CALLS = frozenset({"extract_request", "assess_eligibility", "explain_rejection", "success_message",
                       "get_employee", "get_policies", "submit_leave"})

    def __init__(self, clients):
        self.clients = clients

    def __getattr__(self, name):
        target = getattr(self.clients, name)
        if name not in self.CALLS:
            return target

        async def invoke(*args, **kwargs):
            try:
                return await target(*args, **kwargs)
            except GuardrailBlockedError:
                raise
            except Exception:
                technical_failure()
                raise

        return invoke


class ApiMetrics:
    def __init__(self, registry: CollectorRegistry | None = None):
        self.registry = registry if registry is not None else CollectorRegistry()
        self.requests = Counter("leave_api_requests_total", "Completed HTTP requests, excluding metrics scrapes.",
                                ["method", "route", "status_code"], registry=self.registry)
        self.active = Gauge("leave_api_active_requests", "HTTP requests currently in progress, excluding scrapes.",
                            registry=self.registry)
        self.duration = Histogram("leave_workflow_duration_seconds", "Execution time of one start/resume/cancel operation.",
                                  ["operation", "status"], buckets=DURATION_BUCKETS, registry=self.registry)
        self.errors = Counter("leave_api_technical_errors_total", "Requests with a technical failure, counted once per request.",
                              ["operation"], registry=self.registry)
        self.completed = Counter("leave_workflows_completed_total", "New terminal workflow transitions observed by this process.",
                                 ["status"], registry=self.registry)
        self.ineligible = Counter("leave_workflow_ineligible_total", "New terminal business-ineligibility outcomes.",
                                  registry=self.registry)
        self.security_blocks = Counter("leave_guardrail_blocks_total", "New terminal safety-blocked workflows.",
                                       ["stage"], registry=self.registry)
        for operation in OPERATIONS:
            self.errors.labels(operation)
        for status in TERMINAL_STATUSES:
            self.completed.labels(status)

    @staticmethod
    def is_terminal(snapshot) -> bool:
        status = snapshot.values.get("status")
        # Cancellation is final at the API boundary even when LangGraph retains
        # a paused task's metadata. Do not change that existing recovery behavior.
        return status == "cancelled" or (not snapshot.next and status in TERMINAL_STATUSES)

    def record_completion(self, snapshot, *, was_terminal: bool) -> None:
        observation = _observation.get()
        if was_terminal or not self.is_terminal(snapshot) or (observation and observation.completion_recorded):
            return
        status = snapshot.values["status"]
        self.completed.labels(status).inc()
        if status == "ineligible":
            self.ineligible.inc()
        if snapshot.values.get("security_blocked") is True:
            stage = snapshot.values.get("security_stage")
            self.security_blocks.labels(stage if stage in STAGES else "other").inc()
        elif status in {"error", "submission_unknown"}:
            technical_failure()
        if observation is not None:
            observation.completion_recorded = True

    async def observe_operation(self, operation: str, awaitable):
        started = perf_counter()
        status = "technical_error"
        try:
            response = await awaitable
            status = response.status if response.status in WORKFLOW_STATUSES else "other"
            if response.warnings:
                technical_failure()
            return response
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        except Exception as error:
            if 400 <= getattr(error, "status_code", 500) < 500:
                status = "rejected"
            raise
        finally:
            self.duration.labels(operation, status).observe(max(0, perf_counter() - started))


class MetricsMiddleware:
    def __init__(self, app, metrics):
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") in {"/metrics", "/metrics/"}:
            await self.app(scope, receive, send)
            return
        observation = RequestObservation()
        token = _observation.set(observation)
        status_code = 500
        self.metrics.active.inc()

        async def observe_send(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, observe_send)
        except asyncio.CancelledError:
            status_code = 499
            raise
        except Exception:
            technical_failure()
            raise
        finally:
            try:
                method = scope.get("method", "OTHER")
                if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT"}:
                    method = "OTHER"
                route = getattr(scope.get("route"), "path", "unmatched")
                operation = ROUTE_OPERATIONS.get((method, route), "other")
                self.metrics.requests.labels(method, route, str(status_code)).inc()
                if observation.technical_error or status_code >= 500:
                    self.metrics.errors.labels(operation).inc()
            finally:
                self.metrics.active.dec()
                _observation.reset(token)
