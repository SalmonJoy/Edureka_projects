# LangGraph Leave Workflow FastAPI

A FastAPI wrapper that imports the existing `langGraph_PoC` graph, clients,
MongoDB message memory, and SQLite helpers. All wrapper code lives in this
folder. Shared graph, persistence, and tracing helpers also support the terminal app.

## Setup and run

In PowerShell, using Python 3.10 or later:

```powershell
cd "C:\Salmon\Edureka\AI agents\Observability\langGraph_PoC\langGraph FastAPI"
& "C:\Users\salmo\AppData\Local\Programs\Python\Python311\python.exe" -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --reload --port 8003
```

To use the migrated shared environment already installed in the parent folder:

```powershell
..\.venv\Scripts\python.exe -m pip install -r requirements.txt
..\.venv\Scripts\python.exe -m uvicorn app:app --reload --port 8003
```

Open http://127.0.0.1:8003/docs for Swagger UI. The OpenAPI schema is at
http://127.0.0.1:8003/openapi.json. Press Ctrl+C to stop.

The existing `C:\Salmon\Edureka\AI agents\.env` supplies `OPEN_ROUTER_API_KEY` and
`MONGODB_URI`. Settings, model (`openai/gpt-oss-20b`), employee (`EMP004`), and API URLs
come from the original modules. Keep the three existing FastAPI services running:

| Service | Base URL |
| --- | --- |
| Employee details | `http://127.0.0.1:8000` |
| HR policies | `http://127.0.0.1:8001` |
| Leave application storage | `http://127.0.0.1:8002` |

The wrapper uses FastAPI lifespan to validate MongoDB connectivity, open SQLite,
initialize the shared clients and graph, and close resources on shutdown.

## OpenTelemetry request tracing

Incoming HTTP requests are traced automatically and exported to the local Jaeger
container using OTLP HTTP at `http://127.0.0.1:4318/v1/traces`. Start Jaeger with
`docker start jaeger` if needed, then start this API using the commands above.
Use one worker for the API's SQLite database.

Open http://127.0.0.1:8003/openapi.json to generate a read-only request. In
http://localhost:16686, select service **langgraph-workflow-api** and click
**Find Traces**. Export runs in the background, so allow a few seconds for the
request to appear. Each request has one server span with its HTTP method, route,
status, timing, and exception information when applicable. Incoming W3C
`traceparent` context is preserved; locally initiated requests are all sampled.
Internal ASGI send/receive spans are suppressed. The HTTP instrumentation does
not capture request/response bodies or custom headers. Jaeger uses in-memory storage, so
its traces disappear when its container restarts.

Optional PowerShell overrides, set before starting the API:

```powershell
$env:OTEL_SERVICE_NAME = "langgraph-workflow-api"
$env:OTEL_EXPORTER_OTLP_TRACES_ENDPOINT = "http://127.0.0.1:4318/v1/traces"
# To disable both HTTP and AI tracing instead:
# $env:OTEL_SDK_DISABLED = "true"
```

These settings use the process environment, with no shared `.env` change.
Restart the API after changing them. OTLP export uses a two-second timeout;
export failures are logged and do not fail API requests. Owned tracing resources
are flushed and closed on shutdown, including when application startup fails.

### OpenInference graph and LLM spans

OpenInference LangChain instrumentation shares the HTTP tracer provider and
OTLP exporter. New workflow requests show a waterfall such as
`POST /workflows` → `LangGraph` → `understand_request` → model call. Parallel
employee/policy lookup nodes and eligibility/review nodes appear under the same
request. LLM spans include prompts, final answers, model name, and token counts
when the provider supplies them. Invocation parameters are hidden. Credentials,
authorization fields, and reasoning fields are redacted from exported span
attributes, JSON payloads, exceptions, and status messages.

In Jaeger, select **langgraph-workflow-api**, find a new `POST /workflows` trace,
and expand its graph/model spans. Inspect `input.value`, `output.value`,
`llm.model_name`, and `llm.token_count.*` tags. Existing traces are unchanged.
Each start/resume HTTP request has its own trace; filter the `metadata` JSON
by `thread_id` or `conversation_id` to correlate them. `session.id` is the
conversation ID. OpenTelemetry context is not saved in workflow checkpoints.
Read-only workflow GETs produce an HTTP span without advancing the graph.

Optional process environment settings (restart the API after changing them):

```powershell
# Keep HTTP tracing but disable graph/model spans:
$env:OPENINFERENCE_ENABLED = "false"
# Or retain AI timing/model/token metadata while hiding inputs and outputs:
$env:OPENINFERENCE_HIDE_INPUTS = "true"
$env:OPENINFERENCE_HIDE_OUTPUTS = "true"
```

LangSmith continues to trace workflows separately. No second OpenAI SDK
instrumentor, outbound HTTP instrumentation, OTLP metrics exporter, or log exporter
is installed. OpenInference is initialized only by this API process, not the
terminal application. Setup failures leave HTTP tracing and the API available.

The LangChain instrumentor is process-wide. API lifespans can share it only
with the same provider; a conflicting provider keeps HTTP tracing and skips
AI tracing. Cleanup releases the instrumentor before draining the exporter.

`create_app(tracer_provider=...)` accepts a caller-owned provider for isolated
tests; the caller must shut it down. Tests use in-memory or no-op providers and
fake workflow services, without sending traces to Jaeger or submitting leave.
Use `create_app(openinference_enabled=False)` to isolate HTTP-only tests.

## Prometheus metrics

`GET http://127.0.0.1:8003/metrics` exposes Prometheus text directly, without a
redirect. Install the updated wrapper requirements before starting the API.
The endpoint is omitted from OpenAPI; metrics scrapes are excluded from request
counts, active requests, and technical-error counts. No Prometheus server is
started by this application.

| Metric | Type | Labels |
| --- | --- | --- |
| `leave_api_requests_total` | Counter | `method`, `route`, `status_code` |
| `leave_api_active_requests` | Gauge | None |
| `leave_workflow_duration_seconds` | Histogram | `operation`, `status` |
| `leave_api_technical_errors_total` | Counter | `operation` |
| `leave_workflows_completed_total` | Counter | `status` |
| `leave_workflow_ineligible_total` | Counter | None |

Routes use templates such as `/workflows/{thread_id}`; unknown paths use
`unmatched` and unsupported methods use `OTHER`. Labels contain no employee,
thread, or conversation IDs, request text, raw URLs, or exception messages.

Duration measures each validated `start`, `resume`, or `cancel` operation with
a monotonic clock, including dependency/storage work and excluding time waiting
for the next user request. GETs and request-body validation failures have no
workflow-duration observation. Status labels use the existing bounded workflow
states plus `rejected`, `technical_error`, and `other`. Buckets in seconds are
`0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600, +Inf`.

Technical errors count requests with a dependency failure (including a failed
model call handled by a fallback), storage failure/warning, technical workflow
error, ambiguous submission, or unexpected 5xx response. Multiple failures in
one request count once. Error operations are `start`, `resume`, `cancel`, `get`,
or `other`. Business ineligibility and user cancellation are separate outcomes;
expected 404, 409, and 422 responses do not count as technical failures.

Completion counters record new final outcomes: `submitted`, `ineligible`,
`cancelled`, `error`, and `submission_unknown`. The API's declared cancellation
is final even if a checkpoint retains paused-task metadata. GETs, repeated
cancellation, and recovery of an already completed workflow do not recount it.
Ineligibility also increments its dedicated business counter. A technical
fallback failure can increment the error counter while retaining an ineligible
or submitted outcome.

Registries are isolated per app; tests can inject one with
`create_app(metrics_registry=registry)`. Counters reset on process restart and
do not backfill historical completions. Continue running one API worker.

Example PromQL for request rate, operation latency, and business outcomes:

```promql
sum by (route) (rate(leave_api_requests_total[5m]))
histogram_quantile(0.95, sum by (le, operation) (rate(leave_workflow_duration_seconds_bucket[5m])))
sum by (status) (rate(leave_workflows_completed_total[5m]))
sum(rate(leave_api_technical_errors_total[5m]))
```

## Endpoints

| Method and path | Purpose |
| --- | --- |
| `POST /workflows` | Start a new leave workflow; HTTP `201` |
| `GET /workflows/{thread_id}` | Read saved status without advancing the graph |
| `POST /workflows/{thread_id}/resume` | Answer a prompt or recover unfinished work |
| `POST /workflows/{thread_id}/cancel` | Cancel a pending workflow |

Start and resume requests wait until processing reaches a clarification,
confirmation, or final result. Allow sufficient HTTP client timeout for the
OpenRouter calls; there is no background job or polling requirement.

Every workflow response contains:

```json
{
  "thread_id": "generated-workflow-id",
  "conversation_id": "generated-or-supplied-conversation-id",
  "status": "clarifying",
  "message": "What is the reason for your leave?",
  "interrupt": {
    "prompt_id": "clarification:0",
    "kind": "clarification",
    "question": "What is the reason for your leave?",
    "details": {}
  },
  "application": null,
  "warnings": []
}
```

`details` includes known extracted data for clarification or employee, leave,
balance and policy details for confirmation. `application` contains the saved
API receipt after submission. Inspect `status`, not just the HTTP status code:
an ineligible request or a handled model/API failure is still a saved workflow
result (`ineligible`, `error`, or `submission_unknown`). Successful submission
has status `submitted`.

## Example conversation

Use future dates with adequate notice for the dummy annual-leave policy:

```powershell
$base = "http://127.0.0.1:8003"
$body = @{ request = "I need 3 working days of annual leave starting 2026-11-16 for a family vacation." } | ConvertTo-Json
$started = Invoke-RestMethod -Uri "$base/workflows" -Method Post -ContentType "application/json" -Body $body
$started | ConvertTo-Json -Depth 10
```

If clarification is required, answer its current prompt:

```powershell
$answer = @{ prompt_id = $started.interrupt.prompt_id; answer = "Family vacation" } | ConvertTo-Json
$next = Invoke-RestMethod -Uri "$base/workflows/$($started.thread_id)/resume" -Method Post -ContentType "application/json" -Body $answer
```

When `interrupt.kind` is `confirmation`, review its details and explicitly
approve with a JSON Boolean. This is the step that can submit an application:

```powershell
$review = Invoke-RestMethod -Uri "$base/workflows/$($started.thread_id)"
$answer = @{ prompt_id = $review.interrupt.prompt_id; answer = $true } | ConvertTo-Json
$result = Invoke-RestMethod -Uri "$base/workflows/$($started.thread_id)/resume" -Method Post -ContentType "application/json" -Body $answer
$result | ConvertTo-Json -Depth 10
```

Use `$false` to decline, or cancel a pending request:

```powershell
Invoke-RestMethod -Uri "$base/workflows/$($started.thread_id)/cancel" -Method Post
```

Clarification answers must be nonblank strings. Confirmation answers must be
JSON `true` or `false`; strings such as `"yes"` are rejected. Always use the
current `prompt_id`. Old clarification IDs, repeated approval requests after
completion, and invalid cancellation attempts return HTTP `409`.

To use previous conversation messages for another leave request, pass the
returned `conversation_id` when starting it. Each application gets its own
thread and requires fresh confirmation.

## Persistence and recovery

The wrapper stores checkpoints in **this folder's** `workflow_state.sqlite`,
independent of the terminal app's SQLite file. It retains MongoDB message history
in `Edureka.conversation_messages`. Conversation IDs can be shared with the
terminal app, but the API only finds workflow thread IDs in its own database.

After restarting the server, `GET /workflows/{thread_id}` displays saved status
without calling OpenRouter, MongoDB, or the leave API. Answer its saved prompt using
the same thread and prompt IDs. To recover safe unfinished work, send an empty
JSON object:

```powershell
Invoke-RestMethod -Uri "$base/workflows/$($started.thread_id)/resume" -Method Post -ContentType "application/json" -Body '{}'
```

An empty resume returns an existing prompt, continues safe unfinished nodes, or
returns a completed result. It never answers a confirmation automatically.
Saved message IDs prevent duplicate prompts and final replies during recovery.
Completed submissions return their receipt without another leave POST.

If the workflow stopped at leave submission without a saved receipt, recovery
returns `409` and does not repeat the POST. Inspect
`leave_apply/leave_applications.jsonl` before submitting again. The existing
leave API has no idempotency key, so a POST and checkpoint cannot be committed
as one atomic operation.

Run **one Uvicorn worker** per API database. Modifying operations are serialized
per conversation, with overlapping calls rejected as `409`. Independent
conversations can run concurrently, and the original graph still fetches the
employee and policies in parallel. Use one active writer per conversation
across both the terminal and API apps.

## Errors

- `404`: the workflow does not exist in the API database.
- `422`: invalid request fields, missing answer pair, or wrong answer type.
- `409`: stale prompt, overlapping conversation operation, completed-workflow
  conflict, or unsafe submission recovery.
- `503`: MongoDB or SQLite storage is unavailable. Error responses include
  workflow/conversation IDs when known. No automatic retry is performed.

A failed confirmation transcript write stops before the graph can submit. If
storage fails after a known successful submission, the response includes the
saved receipt with a warning. It does not repeat the leave POST.

## Files and tests

LangSmith tracing is initialized by the shared settings loader. Restart this API
after changing the shared `.env`; Streamlit requests are then traced through this
backend. See the [parent tracing setup](../README.md#langsmith-tracing). Workflow
IDs appear as `thread_id` metadata, including clarification/confirmation resumes.
One **Leave request** parent contains the graph executions and checkpoint updates
across those resumes. Its IDs survive SQLite recovery. GET requests create no
traces. No HTTP contracts or confirmation requirements change. Use an environment
with `langsmith==0.14.17`; restart Uvicorn with that interpreter after migrating.

- `app.py`: FastAPI lifespan, routes, and error responses.
- `api_service.py`: graph orchestration and per-conversation locks.
- `api_models.py`: HTTP request/response models.
- `tests/test_api.py`: HTTP, restart, concurrency, validation, and storage tests.

From this folder, run the wrapper tests:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tests use temporary SQLite files and fake LLM/API/MongoDB clients. They do not
submit a live leave application. The existing project's tests remain unchanged.
