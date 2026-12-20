# Repository Guidelines

## Project Structure & Module Organization

Read the [workspace guide](../AGENTS.md) first. This directory contains the
standalone fictional employee lookup API used by the leave workflow.

- `main.py`: FastAPI application, Pydantic `Employee` model, fictional `EMPLOYEES` records, and `GET /employees/{employee_id}` endpoint.
- `requirements.txt`: pinned runtime dependencies (FastAPI and Uvicorn).
- `README.md`: setup instructions, API examples, and response behavior.

There are currently no test or asset directories. Keep this service self-contained; LangGraph integration lives outside its scope. Treat `.venv/` and `__pycache__/` as generated artifacts; do not add them to commits.

## Build, Test, and Development Commands

Use Python 3.10 or later. From `Observability/emp_details`, with the intended
Python environment activated:

```powershell
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

The server runs at `http://127.0.0.1:8000`; `/docs` and `/openapi.json`
describe the API. Docker build/run instructions are in [README.md](README.md).

## Coding Style & Naming Conventions

Follow the existing Python style: four-space indentation, double-quoted strings, type annotations, `snake_case` functions and variables, `PascalCase` models, and uppercase constants. No formatter or linter is configured.

Keep employee IDs case-sensitive, using the `EMP001` pattern. Store dates as
`YYYY-MM-DD`, keep leave balances nonnegative, and reference an existing employee
in `manager_id` or use `None`. Shared clients expect `EMP004` and validate this
schema; review [shared models](../langGraph_PoC/models.py) and evaluation fixtures
when changing fields or placeholder records. Keep graph orchestration outside
this service.

## Testing Guidelines

No dedicated automated suite exists in this component. With an authorized
local server running, smoke-test a known employee:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/employees/EMP001
```

Verify HTTP 200 and the documented fields. Confirm unknown IDs and lowercase
`emp001` return HTTP 404 with `{"detail":"Employee not found"}`. Put new tests
in `tests/test_*.py`, use FastAPI's test client with fictional records, and
register the suite in the workspace definition-of-done helper.

## Commit & Pull Request Guidelines

Existing Git subjects are brief descriptions without a consistent prefix convention. Prefer concise, imperative subjects such as `Add employee lookup validation`.

Keep commits focused. Pull requests should explain the change, link relevant issues, describe API effects, and report validation performed. Include request/response examples for endpoint changes; screenshots are unnecessary for this API-only service.

## Security & Configuration

Use fictional employee data only. This learning service has no authentication or database; keep local development bound to the default loopback address. Never commit credentials or real personnel information.
