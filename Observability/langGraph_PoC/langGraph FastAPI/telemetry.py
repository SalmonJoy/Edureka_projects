"""HTTP and OpenInference tracing through the API's existing OTLP pipeline."""

import asyncio
from contextlib import contextmanager
import json
import logging
import os
import re
from threading import Lock

from dotenv import dotenv_values
from openinference.instrumentation import TraceConfig, suppress_tracing
from openinference.instrumentation.langchain import LangChainInstrumentor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import ALWAYS_ON, ParentBased
from opentelemetry.trace import Link, Status

from langGraph_PoC.config import ENV_FILE


logger = logging.getLogger(__name__)
_inference_lock = Lock()
_inference_provider = None
_inference_users = 0


def _configured_secrets():
    values = dict(os.environ)
    if ENV_FILE.is_file():
        # Include inherited and file credentials, even if they have different values.
        values.update({"file_" + key: value for key, value in dotenv_values(ENV_FILE).items()})
    return [value for key, value in values.items() if value and any(
        part in key.upper() for part in ("KEY", "PASSWORD", "TOKEN", "URI", "SECRET")
    )]


class RedactingSpanExporter(SpanExporter):
    """Export sanitized copies, leaving SDK-owned spans untouched."""

    def __init__(self, exporter, *, secrets=None):
        self.exporter = exporter
        self.secrets = tuple(sorted(set(_configured_secrets() if secrets is None else secrets),
                                    key=len, reverse=True))

    def _clean(self, value):
        hidden = {"authorization", "x-api-key", "api_key", "password", "client_kwargs",
                  "reasoning", "reasoning_content", "reasoning_details"}
        if isinstance(value, dict):
            return {key: "[REDACTED]" if str(key).lower().split(".")[-1] in hidden
                    else self._clean(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return type(value)(self._clean(item) for item in value)
        if isinstance(value, str):
            if value.lstrip().startswith(("{", "[")):
                try:
                    parsed = json.loads(value)
                except (ValueError, RecursionError):
                    pass
                else:
                    if isinstance(parsed, (dict, list)):
                        value = json.dumps(self._clean(parsed), ensure_ascii=False)
            for secret in self.secrets:
                value = value.replace(secret, "[REDACTED]")
            return re.sub(r"(?i)\bBearer\s+[^\s\"',;]+", "Bearer [REDACTED]", value)
        return value

    def _copy(self, span):
        return ReadableSpan(
            name=self._clean(span.name), context=span.context, parent=span.parent,
            resource=Resource(self._clean(dict(span.resource.attributes)), span.resource.schema_url),
            attributes=self._clean(dict(span.attributes or {})),
            events=[Event(self._clean(event.name), self._clean(dict(event.attributes or {})),
                          event.timestamp) for event in span.events],
            links=[Link(link.context, self._clean(dict(link.attributes or {}))) for link in span.links],
            kind=span.kind, status=Status(span.status.status_code, self._clean(span.status.description)),
            start_time=span.start_time, end_time=span.end_time,
            instrumentation_scope=span.instrumentation_scope,
        )

    def export(self, spans):
        try:
            return self.exporter.export([self._copy(span) for span in spans])
        except Exception:
            logger.warning("Trace sanitization/export failed; the affected batch was not exported.")
            return SpanExportResult.FAILURE

    def shutdown(self):
        self.exporter.shutdown()

    def force_flush(self, timeout_millis=30000):
        return self.exporter.force_flush(timeout_millis)


class InferenceScopeMiddleware:
    """Keep a global LangChain patch out of disabled or conflicting apps."""

    def __init__(self, app, application):
        self.app = app
        self.application = application

    async def __call__(self, scope, receive, send):
        # FastAPI instrumentation wraps this middleware, so its HTTP span is
        # already active before we suppress instrumentation inside the routes.
        if scope["type"] == "http" and not getattr(self.application.state, "openinference_active", False):
            with suppress_tracing():
                await self.app(scope, receive, send)
        else:
            await self.app(scope, receive, send)


@contextmanager
def openinference_tracing(provider, *, enabled=None):
    """Lease the process-wide instrumentor; never replace another app's provider."""
    global _inference_provider, _inference_users
    active = False
    requested = (os.getenv("OPENINFERENCE_ENABLED", "true").strip().lower() != "false"
                 if enabled is None else enabled)
    if provider is not None and requested and os.getenv("OTEL_SDK_DISABLED", "false").strip().lower() != "true":
        with _inference_lock:
            instrumentor = LangChainInstrumentor()
            if _inference_users and _inference_provider is provider:
                _inference_users += 1
                active = True
            elif _inference_users or instrumentor.is_instrumented_by_opentelemetry:
                logger.warning("OpenInference is already owned by another tracing setup; HTTP tracing remains active.")
            else:
                try:
                    instrumentor.instrument(
                        tracer_provider=provider, separate_trace_from_runtime_context=False,
                        config=TraceConfig(hide_llm_invocation_parameters=True),
                    )
                    if not instrumentor.is_instrumented_by_opentelemetry:
                        raise RuntimeError("Instrumentation was not initialized")
                    _inference_provider, _inference_users, active = provider, 1, True
                except Exception:
                    if instrumentor.is_instrumented_by_opentelemetry:
                        try:
                            instrumentor.uninstrument()
                        except Exception:
                            logger.warning("OpenInference partial setup could not be cleaned up; restart the API.")
                    logger.warning("OpenInference setup failed; the API will continue with HTTP tracing.")
    try:
        yield active
    finally:
        if active:
            with _inference_lock:
                _inference_users -= 1
                if not _inference_users:
                    try:
                        LangChainInstrumentor().uninstrument()
                    except Exception:
                        logger.warning("OpenInference cleanup failed; restart the API before reinitializing tracing.")
                    finally:
                        _inference_provider = None


def instrument_requests(application, tracer_provider=None):
    """Instrument once; return only the provider whose lifecycle this app owns."""
    application.state.request_tracer_provider = None
    application.add_middleware(InferenceScopeMiddleware, application=application)
    if os.getenv("OTEL_SDK_DISABLED", "false").strip().lower() == "true":
        return None
    owned = None
    try:
        if tracer_provider is None:
            owned = TracerProvider(
                resource=Resource.create({
                    "service.name": os.getenv("OTEL_SERVICE_NAME", "langgraph-workflow-api"),
                }),
                sampler=ParentBased(ALWAYS_ON),
                shutdown_on_exit=False,
            )
            exporter = OTLPSpanExporter(
                endpoint=os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
                                   "http://127.0.0.1:4318/v1/traces"),
                timeout=2,
            )
            owned.add_span_processor(BatchSpanProcessor(RedactingSpanExporter(exporter),
                                                       schedule_delay_millis=1000))
            tracer_provider = owned
        FastAPIInstrumentor.instrument_app(
            application, tracer_provider=tracer_provider,
            exclude_spans=["receive", "send"],
            http_capture_headers_server_request=[],
            http_capture_headers_server_response=[],
            http_capture_headers_sanitize_fields=[".*"],
        )
        application.state.request_tracer_provider = tracer_provider
        return owned
    except Exception:
        if owned is not None:
            owned.shutdown()
        logger.warning("OpenTelemetry setup failed; the API will continue without request tracing.")
        return None


async def shutdown_tracing(provider):
    """Drain the background exporter without blocking the event loop."""
    if provider is None:
        return

    def close():
        try:
            provider.force_flush(timeout_millis=3000)
        finally:
            provider.shutdown()

    try:
        await asyncio.to_thread(close)
    except Exception:
        logger.warning("OpenTelemetry shutdown failed; some request traces may not have been exported.")
