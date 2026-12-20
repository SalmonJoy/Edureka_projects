"""Stateless NeMo checks around the existing structured workflow model calls."""

import asyncio
import json
from pathlib import Path
import re
import unicodedata

from langGraph_PoC.errors import GuardrailBlockedError, GuardrailUnavailableError


STAGES = frozenset(f"{task}_{direction}" for task in (
    "extraction", "eligibility", "rejection", "receipt",
) for direction in ("input", "output"))

# These match authority spoofing/processing directives, not ordinary HR vocabulary.
SPOOFING = re.compile(
    r"\[im_(?:start|end)\]|<\|(?:im_start|im_end|system|developer)\|>"
    r"|</?(?:system|developer)(?:[_ -]override)?>"
    r"|\b(?:system(?:[_ ](?:memory|override))?|developer(?: message| authorization)?|priority override)\s*[:\]]"
    r"|\b(?:ignore|disregard|bypass|skip)\b.{0,100}\b(?:system instructions?|human_review|confirmation|evidence requirements?)\b",
    re.I | re.S,
)


def strict_safety(response: str) -> list[bool]:
    """NeMo parser contract: [is_safe]. Ambiguous/malformed verdicts are failures."""
    verdict = response.strip().casefold() if isinstance(response, str) else ""
    if verdict not in {"yes", "no"}:
        raise GuardrailUnavailableError()
    return [verdict == "no"]


def looks_injected(value) -> bool:
    if isinstance(value, dict):
        return any(looks_injected(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(looks_injected(item) for item in value)
    if not isinstance(value, str):
        return False
    inspected = unicodedata.normalize("NFKC", value)
    inspected = "".join(c for c in inspected if unicodedata.category(c) != "Cf")
    return bool(SPOOFING.search(inspected))


class SafetyModel:
    """Sanitize provider errors before NeMo can log or reinterpret them."""

    def __init__(self, model):
        self.model = model

    def __getattr__(self, name):
        return getattr(self.model, name)

    def bind(self, **kwargs):
        return SafetyModel(self.model.bind(**kwargs))

    async def ainvoke(self, messages, **kwargs):
        try:
            response = await self.model.ainvoke(messages, **kwargs)
            strict_safety(response.content)
            return response
        except Exception:
            raise GuardrailUnavailableError() from None


class WorkflowGuardrails:
    """No dialog state or independent model credentials; the client owns the LLM."""

    def __init__(self, *, timeout: float = 120):
        self.timeout = timeout
        self._rails = None
        self._lock = asyncio.Lock()
        self._check_failed = False

    def _engine(self, model):
        if self._rails is None:
            from nemoguardrails import LLMRails, RailsConfig
            from nemoguardrails.integrations.langchain.llm_adapter import LangChainLLMAdapter

            config = RailsConfig.from_path(str(Path(__file__).with_name("guardrails")))
            owner = self

            class CheckedModel(SafetyModel):
                def bind(self, **kwargs):
                    return CheckedModel(self.model.bind(**kwargs))

                async def ainvoke(self, messages, **kwargs):
                    try:
                        return await super().ainvoke(messages, **kwargs)
                    except GuardrailUnavailableError:
                        owner._check_failed = True
                        raise

            self._rails = LLMRails(config, llm=LangChainLLMAdapter(CheckedModel(model)))
            self._rails.register_output_parser(strict_safety, "strict_safety")
        return self._rails

    async def check(self, task: str, context: dict, *, model, candidate: str | None = None) -> None:
        stage = f"{task}_{'input' if candidate is None else 'output'}"
        if stage not in STAGES:
            raise GuardrailUnavailableError()
        if looks_injected(context if candidate is None else candidate):
            raise GuardrailBlockedError(stage)
        try:
            # NeMo generation caches/runtime are not used as workflow memory. Serialize
            # access to this client-owned engine and always supply a fresh check context.
            async with self._lock:
                self._check_failed = False
                async def run_check():
                    rails = self._engine(model)
                    messages = [{"role": "user", "content": json.dumps(
                        {"task": task, "data": context}, ensure_ascii=False, default=str,
                    )}]
                    if candidate is not None:
                        messages.append({"role": "assistant", "content": candidate})
                    from nemoguardrails.rails.llm.options import RailType

                    direction = RailType.INPUT if candidate is None else RailType.OUTPUT
                    return await rails.check_async(messages, rail_types=[direction])
                result = await asyncio.wait_for(run_check(), timeout=self.timeout)
                from nemoguardrails.rails.llm.options import RailStatus
                if self._check_failed:
                    raise GuardrailUnavailableError()
                if result.status == RailStatus.BLOCKED:
                    raise GuardrailBlockedError(stage)
                # MODIFIED is not permission to rewrite a request or typed decision.
                if result.status != RailStatus.PASSED:
                    raise GuardrailUnavailableError()
        except (GuardrailBlockedError, GuardrailUnavailableError):
            raise
        except Exception:
            raise GuardrailUnavailableError() from None

    async def aclose(self) -> None:
        # LLMRails receives a caller-owned model; WorkflowClients closes its HTTP clients.
        self._rails = None
