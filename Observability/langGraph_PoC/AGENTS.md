# Workflow Project Guidelines

Read the [workspace guide](../AGENTS.md) first. This package is shared by the
terminal interface and the workflow HTTP API.

## Structure and More Specific Guides

- `workflow.py` defines the graph, date arithmetic, and deterministic eligibility guards.
- `models.py`, `clients.py`, and `config.py` define state/contracts, service calls, and settings.
- `conversation_memory.py` stores MongoDB transcripts; `workflow_persistence.py` manages SQLite recovery.
- `safety.py` and `guardrails/` configure NeMo; read [GUARDRAILS.md](GUARDRAILS.md) for its behavior.
- `tracing.py` and `trace_inspection.py` handle LangSmith export and inspection.
- Before HTTP-wrapper changes, read the [API guide](<langGraph FastAPI/AGENTS.md>).
- Before golden-data/uploader changes, read the [evaluation guide](evaluation/AGENTS.md).

## Commands

From `Observability`, using the shared environment or another activated environment:

```powershell
python langGraph_PoC/main.py
python -m unittest discover -s langGraph_PoC/tests -v
```

The terminal workflow needs the local services, configured MongoDB, and an
OpenRouter key. Automated tests mock these dependencies. Follow the root
definition-of-done check after code, dependency, or runtime-config changes.

## Workflow Invariants

Keep nodes focused and return partial state updates. Every new request starts
a fresh workflow and confirmation decision. Only an explicit Boolean approval
may authorize the submission node. Recheck trusted policy/date/balance guards
before submission, including for recovered checkpoints.

Preserve saved receipts, block ambiguous POST recovery, and avoid automatic
submission retries. Use one process per SQLite file and one active writer per
conversation. Keep transcripts separate from graph checkpoints; never place
clients, credentials, or reasoning in state.

NeMo checks must fail closed and distinguish deliberate security blocks from
unavailable checks. Preserve structured-output validation and check candidates
before repair reuse. Use temporary SQLite and fake clients in tests; cover
clarification, confirmation, cancellation, recovery, and unknown outcomes.
