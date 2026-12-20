# Repository Guidelines

## Project Guides

This Python 3.10+ leave-assistant demo belongs to the `AI agents` Git repository.
Read this guide first, then every affected project's guide. Nested guides
supplement their ancestors; load unrelated guides only as needed.

| Project or component | Read before working there |
| --- | --- |
| Employee lookup API, port 8000 | [emp_details/AGENTS.md](emp_details/AGENTS.md) |
| HR policy API, port 8001 | [HR_policy/AGENTS.md](HR_policy/AGENTS.md) |
| Leave submission storage, port 8002 | [leave_apply/AGENTS.md](leave_apply/AGENTS.md) |
| Shared workflow, clients, memory, guardrails | [langGraph_PoC/AGENTS.md](langGraph_PoC/AGENTS.md) |
| Workflow HTTP API, port 8003 | [API wrapper guide](<langGraph_PoC/langGraph FastAPI/AGENTS.md>) |
| Golden dataset and uploader | [Evaluation guide](langGraph_PoC/evaluation/AGENTS.md) |
| Streamlit UI, port 8501 | [Langchain_steamlit/AGENTS.md](Langchain_steamlit/AGENTS.md) |
| Injection evaluation | [AI_Safety/AGENTS.md](AI_Safety/AGENTS.md) |
| Privacy evaluation | [PII evaluation guide](AI_Safety/pii_sensitive/AGENTS.md) |
| Prometheus and Grafana | [monitoring/AGENTS.md](monitoring/AGENTS.md) |

Preserve the existing `Langchain_steamlit` spelling. Component `tests/` folders
hold automated tests; `langGraph_PoC/Assignment_flow.png` illustrates the graph.

## Build, Test, and Development Commands

No compilation is required. Use `langGraph_PoC/.venv` or a component environment
with its pinned requirements. From `Observability`:

```powershell
python -m venv langGraph_PoC/.venv
.\langGraph_PoC\.venv\Scripts\python.exe -m pip install -r langGraph_PoC/requirements.txt
```

Project guides list startup commands and checks.

## Coding Style & Naming Conventions

Use four-space indentation, double-quoted strings, type annotations, `snake_case` functions/modules, `PascalCase` classes, and uppercase constants. Keep graph nodes focused and return partial state updates. No formatter or linter is configured; match nearby code.

## Testing Guidelines

Use `unittest`, `unittest.mock`, temporary storage, and Streamlit `AppTest`.
Name tests `test_*.py` with `test_*` methods. After code, test, dependency, or
runtime configuration changes, apply the [definition-of-done skill](.agents/skills/definition-of-done/SKILL.md)
and run the full suite on the final code:

```powershell
.\langGraph_PoC\.venv\Scripts\python.exe .\.agents\skills\definition-of-done\scripts\run_tests.py
```

Report failures, skips, or blocked checks. Mock external services and leave
submissions. Register new test locations in the skill's helper. Documentation-only
edits do not require a test run unless requested. No coverage threshold is configured.

## Commit & Pull Request Guidelines

History uses short descriptive subjects without consistent prefixes. Prefer imperative subjects such as `Add workflow recovery validation`. Keep commits focused. PRs should explain behavior, link issues, report validation, and include relevant API examples or UI screenshots.

## Security & Configuration

Shared configuration loads from `../.env`; keep credentials and real personnel data out of commits and traces. Exclude virtual environments, caches, and runtime databases. Preserve explicit submission confirmation and avoid automatic leave-POST retries. Use one worker per SQLite database and one active writer per conversation.
