# Workflow HTTP API Guidelines

Read the [workspace guide](../../AGENTS.md) and [shared workflow guide](../AGENTS.md)
before editing this wrapper. Keep shared business logic in the parent package.

## Structure and Commands

`app.py` owns app creation, lifespan, routes, and dependency injection.
`api_models.py` defines HTTP contracts; `api_service.py` coordinates locking,
memory, checkpoints, and workflow responses. `telemetry.py` and `metrics.py`
provide observability. See [README.md](README.md) for request examples.

From this directory with an environment containing its requirements:

```powershell
python -m uvicorn app:app --host 127.0.0.1 --port 8003 --workers 1
python -m unittest discover -s tests -v
```

## HTTP and Persistence Contracts

Preserve workflow start/get/resume/cancel routes and `/metrics`. `GET` reads
saved state without advancing the graph. Empty resume recovers safe work;
it must not supply approval. Clarifications require text, confirmations require
JSON Booleans, and answers must match the current prompt ID.

Preserve workflow/thread identity, receipts, warnings, and 404/409/422/503
semantics. A handled workflow error can be a successful HTTP response;
clients must inspect workflow status. Keep API SQLite separate from terminal
SQLite. Serialize mutations per conversation; use one worker.

## Testing and Observability

Use `create_app` injection hooks, fake clients/memory, temporary checkpoints,
isolated metric registries, and no-op or in-memory tracer providers. Cover
stale answers, replay, recovery, cancellation, and receipt preservation.

Keep metric labels bounded: no employee/thread/conversation IDs or request
text. Security blocks, technical failures, and business ineligibility have
separate counters. Share the HTTP provider with OpenInference, sanitize exports,
and close owned resources through lifespan. Run the root completion gate after
changes; tests must not contact Jaeger, MongoDB, or a model provider.
