# Repository Guidelines

## Project Structure & Module Organization

This directory contains a standalone FastAPI service for LangGraph learning exercises, within the larger `AI agents` repository.

- `main.py`: FastAPI application, Pydantic `Employee` model, fictional `EMPLOYEES` records, and `GET /employees/{employee_id}` endpoint.
- `requirements.txt`: pinned runtime dependencies (FastAPI and Uvicorn).
- `README.md`: setup instructions, API examples, and response behavior.

There are currently no test or asset directories. Keep this service self-contained; LangGraph integration lives outside its scope. Treat `.venv/` and `__pycache__/` as generated artifacts; do not add them to commits.

## Build, Test, and Development Commands

Use Python 3.10 or later. Run these PowerShell commands from `LangGraph/emp_details`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```

These commands create an environment, install dependencies, and start the development server at `http://127.0.0.1:8000`. No separate build step is required. Use `/docs` for interactive API checks and `/openapi.json` to inspect the schema.

## Coding Style & Naming Conventions

Follow the existing Python style: four-space indentation, double-quoted strings, type annotations, `snake_case` functions and variables, `PascalCase` models, and uppercase constants. No formatter or linter is configured.

Keep employee IDs case-sensitive, using the `EMP001` pattern. Store dates as `YYYY-MM-DD`, keep leave balances nonnegative, and reference an existing employee in `manager_id` or use `None`. Update the README when changing API behavior.

## Testing Guidelines

No automated test framework or coverage threshold is configured. With the server running, smoke-test a known employee:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/employees/EMP001
```

Verify HTTP 200 and the documented fields. Confirm unknown IDs and lowercase `emp001` return HTTP 404 with `{"detail":"Employee not found"}`. If introducing automated tests, place them in `tests/test_*.py` and document their dependencies and execution command.

## Commit & Pull Request Guidelines

Existing Git subjects are brief descriptions without a consistent prefix convention. Prefer concise, imperative subjects such as `Add employee lookup validation`.

Keep commits focused. Pull requests should explain the change, link relevant issues, describe API effects, and report validation performed. Include request/response examples for endpoint changes; screenshots are unnecessary for this API-only service.

## Security & Configuration

Use fictional employee data only. This learning service has no authentication or database; keep local development bound to the default loopback address. Never commit credentials or real personnel information.
