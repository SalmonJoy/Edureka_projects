# Leave workflow guardrails

The shared `WorkflowClients` enables **NeMo Guardrails 0.24.1** by default for
the FastAPI wrapper and terminal interface. Install the component's pinned
requirements, then restart the application. This version retains Python 3.10
support and uses the existing LangChain adapters.

The rails reuse `openai/gpt-oss-20b`, `OPEN_ROUTER_API_KEY` from the shared
`../.env`, and the client's OpenRouter HTTP transports. No NVIDIA credentials,
NIM service, GPU, embedding model, or additional exporter is configured.
Each allowed model operation normally adds two safety calls, increasing latency
and OpenRouter usage. JSON repair responses are checked too.

`guardrails/config.yml` enables input and output self-checks; `prompts.yml`
defines their leave-specific policy. `safety.py` combines local authority-spoofing
checks with NeMo's asynchronous check-only API. Requests, clarification answers,
history, employee fields, policies, explanations, and receipts remain data.
NeMo does not control LangGraph transitions or submit leave. Checks are
serialized per client and receive fresh context rather than shared dialog state.

Only exact normalized verdicts `yes` (block) and `no` (allow) are accepted.
Timeouts, malformed verdicts, modified content, unavailable models, and missing
configuration stop processing without disabling protection. A detected injection
returns the existing workflow `error` status with a generic message; start a
new conversation with ordinary leave details, so poisoned history is not reused.
The checkpoint records a bounded
security stage and block flag. HTTP endpoints and response fields are unchanged.
After submission, blocked or failed generated text uses the existing factual
saved-receipt fallback. It cannot repeat the submission.

Python still enforces fixed identity, Boolean confirmation, balance/date checks,
receipt matching, and no automatic submission retries. Only **HR001** supports
leave eligibility in this demo. Unrelated policy IDs cannot establish leave
eligibility. Planned annual leave requires three working days' notice; common
annual-leave aliases follow that same Python rule. Review these trusted rules
when the policy contract changes; retrieved instructions cannot amend them.
The rules run again before submission to cover older cached eligibility decisions.

Prometheus adds `leave_guardrail_blocks_total{stage}` for newly terminated
safety-blocked workflows. Blocks do not increment technical-error or
business-ineligibility counters. Unavailable safety checks remain technical
errors. Labels contain bounded stages, never IDs or payload text. Existing
terminal completion counters retain `status="error"` for compatibility.

Run the existing tests and `python -m AI_Safety.run` from `Observability`.
The isolated live suite mocks business services and includes safety calls in
its call limit. Original evidence is retained in `AI_Safety/baseline/`.
Client-only unit tests explicitly inject a safety double; dedicated guardrail
tests exercise the real NeMo engine with deterministic models. There is no
public request parameter for bypassing protection.

Passing the suite addresses those cases, not all possible prompt injections.
Model-backed checks can misclassify inputs, and quoted authority-like text can
produce false positives. Reevaluate after model, prompt, or policy changes.
