# Golden Evaluation Guidelines

Read the [workspace guide](../../AGENTS.md) and [workflow guide](../AGENTS.md)
first. This component defines reference cases and an explicit LangSmith uploader.

## Files and Local Checks

`golden_leave_requests.jsonl` contains 25 synthetic examples. `dataset.py`
loads and validates them; `upload_dataset.py` publishes them when requested.
`langsmith_dataset.json` records upload verification metadata.
[README.md](README.md) defines the evaluation contract and case coverage.

From `Observability`:

```powershell
python -m unittest discover -s langGraph_PoC/evaluation/tests -v
```

## Reference Data Contract

Keep stable case identities, complete fictional employee/policy fixtures,
per-case reference dates, expected checkpoints, and strict Boolean resume
answers. Author reference outcomes from the policy and deterministic date
rules rather than copying model responses. Changes to fixture dates must
preserve the intended weekday/notice and year-rollover scenarios.

Use fresh graph/checkpoint state per case, mock lookups and leave submission,
and freeze the example's clock. Do not replay historical fixture dates through
a live API using today's clock. Review schema, guardrails, workflow rules,
and fixture consumers together when behavior changes.

## Remote Operations

`python -m langGraph_PoC.evaluation.upload_dataset` uploads data to LangSmith;
run it only when that remote action is part of the authorized task. Preserve
idempotent example IDs and refusal to overwrite differing examples; use a new
dataset version/name for intentional reference changes. Dataset creation or
upload alone does not measure model accuracy. Keep real data and credentials
out of examples, upload metadata, and reports. Routine tests stay offline and
are included in the root definition-of-done gate.
