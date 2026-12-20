# Leave Storage API Guidelines

Read the [workspace guide](../AGENTS.md) first. This is the standalone dummy
submission-storage service on port 8002.

## Structure and Commands

`main.py` owns request validation, receipt creation, the append lock, and the
fixed `LEAVE_APPLICATIONS_FILE` path. `requirements.txt` pins dependencies;
[README.md](README.md) describes the payload and response.

From `leave_apply`, with the intended environment activated:

```powershell
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8002 --workers 1
```

## Submission Contract

`POST /leave-applications` validates nested `employee` and `leave` objects,
then returns HTTP 201 with a UUID, UTC submission timestamp, and the saved
payload. Preserve exact employee/leave values: the workflow client checks
receipt equality. Reject reversed dates and invalid fields with HTTP 422;
sanitize file-write failures as HTTP 500.

Append one JSON-serialized UTF-8 line per record under the process-local lock.
Preserve previous records and escaped newlines. Run one process. Submission
does not approve leave, deduct balance, enforce HR policy, or deduplicate
requests. Coordinate changes to those semantics with workflow consumers.
Never commit the runtime JSONL file or real personnel information.

## Validation

There is no dedicated test directory. Add new tests under `tests/test_*.py`
and register them in the workspace definition-of-done helper. Redirect
`LEAVE_APPLICATIONS_FILE` to a temporary file; test receipt identity, append
preservation, invalid input, and write failures. Routine tests must not POST
to the running service or modify its existing application records.
