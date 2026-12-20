# HR Policy API Guidelines

Read the [workspace guide](../AGENTS.md) first. This component is the dummy
policy-retrieval service on port 8001.

## Structure and Commands

- `main.py` contains the FastAPI app, request/response models, and `POLICY_CHUNKS`.
- `requirements.txt` pins dependencies; [README.md](README.md) documents examples.
- From `HR_policy`, with the intended environment activated:

```powershell
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8001
```

## API Contract

`POST /policies/search` accepts a nonblank string `query` and returns that
exact string with five fictional chunks, ordered `HR001` through `HR005`.
Each chunk has `chunk_id`, `title`, and `content`. Preserve the original query's
spacing; reject missing, blank, null, or nonstring queries with HTTP 422.
This service returns fixed evidence rather than ranked similarity results.

Keep the service self-contained. A policy change can affect the workflow's
trusted HR001 leave rules, guardrail prompts, golden references, and safety
fixtures. Review those consumers when changing policy meaning or chunk IDs.
Do not put real employee information or credentials in policy content.

## Validation

There is no dedicated test directory here. For new tests, use
`tests/test_*.py` and an in-process FastAPI test client. Check exact query echo,
chunk order/schema, repeatable results across different queries, and invalid
input handling. Add the new suite to the workspace definition-of-done helper.
Follow the root completion check after code or policy changes; use fictional
data and mocked consumers instead of paid model calls for routine tests.
