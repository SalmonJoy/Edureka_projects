# Streamlit UI Guidelines

Read the [workspace guide](../AGENTS.md) first and apply the available
`developing-with-streamlit` skill for UI development and testing. Preserve this
directory's existing spelling.

## Structure and Commands

- `app.py`: chat rendering, sidebar, review and receipt panels.
- `ui_state.py`: session transitions, queued actions and replay prevention.
- `api_client.py`: HTTP calls, response validation and timeouts.
- `.streamlit/config.toml`: visual theme; `tests/test_ui.py`: client, state and AppTest checks.

From `Langchain_steamlit`, with its pinned requirements installed:

```powershell
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
python -m unittest discover -s tests -v
```

## Interaction Contracts

The UI talks only to the workflow HTTP API; do not import backend databases,
graph modules, or shared credentials. Preserve stable widget keys, session
state, message/receipt deduplication, and one-shot queued actions.

Only the explicit approval button supplies Boolean confirmation. Chat text,
page refresh, workflow loading and empty recovery cannot approve leave. Preserve
the current prompt ID, read-only status refresh, disabled controls while busy
or uncertain, and saved receipts after errors. Do not automatically retry POSTs.
Keep the distinction between starting a new conversation and cancelling a
saved workflow. Use future dates for manual examples.

## Verification

Use the existing fake API and HTTPX MockTransport. Test widget behavior with
headless `AppTest`; a test run needs no server, browser, real API key, or leave
submission. Cover clarification, approval/decline, stale responses, timeouts,
recovery and rerun safety. Follow the root definition-of-done gate after code
or theme/dependency changes. See [README.md](README.md) for supported UI behavior.
