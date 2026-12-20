---
name: definition-of-done
description: Run the Observability workspace's automated regression tests after code, test, dependency, or runtime configuration changes and before declaring implementation complete. Also use when asked to run this workspace's tests. Documentation-only edits do not require a run unless requested.
---

# Definition of done

Use this completion check for code changes in the `Observability` workspace.
Run it after the final batch of edits, including any fixes, before reporting
that implementation is complete.

## Run the automated suites

From the workspace root:

```powershell
.\langGraph_PoC\.venv\Scripts\python.exe .\.agents\skills\definition-of-done\scripts\run_tests.py
```

The helper resolves the workspace from its own location and runs six `unittest`
suites in separate processes with their required working directories: workflow
and guardrails, golden dataset, FastAPI/metrics/tracing, Streamlit UI, injection
runner, and privacy runner. It includes headless Streamlit `AppTest` tests.
The test count is discovered on each run; do not hard-code the current total.
If adding tests in a new location, update the helper's suite list.

The helper uses the shared virtual environment when present, runs two suites
concurrently, and gives each suite 300 seconds. Use `--python PATH`, `--jobs 1`,
or `--timeout SECONDS` when the environment requires it. `--list` previews
commands. Verbose logs and `summary.json` are saved outside the repository in
the printed temporary directory. Exit 0 means every suite passed; missing
suites, zero discovered tests, timeouts, or failures produce a nonzero exit.

## Complete the change

- Inspect failed-suite logs. Fix failures caused by the requested change within
  its authorized scope, then rerun so the results describe the final code.
- Keep existing assertions and mocked dependency boundaries. Do not skip tests
  or change expectations merely to obtain a passing result.
- Report tests run, failures, errors, skips, and any missing prerequisites.
  Report blocked checks honestly rather than declaring the change verified.
- These suites use mocked models/services and temporary storage. Live runs of
  `AI_Safety.run` or `AI_Safety.pii_sensitive.run`, paid model evaluations,
  service startup, database operations, and submissions require their own task
  authorization; they are not part of this completion check.
