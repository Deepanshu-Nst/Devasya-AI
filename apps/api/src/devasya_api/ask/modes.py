"""Answer modes: which model answers and with how much reasoning.

* ``auto``: ``LLM_MODEL`` exactly as configured (the behaviour before modes existed).
* ``fast``: ``LLM_FAST_MODEL``; unset, ``openai/gpt-oss-20b`` on Groq, else ``LLM_MODEL``.
* ``deep``: ``LLM_MODEL`` with ``reasoning_effort`` (``LLM_DEEP_REASONING_EFFORT``; ``auto``
  sends ``high`` only where the parameter is known to be accepted: Groq gpt-oss models) and a
  larger output limit, because reasoning tokens count against it.
"""

from __future__ import annotations

from dataclasses import dataclass

from devasya_api.core.config import Settings
from devasya_api.domain.ask import AnswerSpeed
from devasya_api.llm.protocols import LLMProvider

GROQ_FAST_MODEL = "openai/gpt-oss-20b"


@dataclass(frozen=True, slots=True)
class GenerationPlan:
    mode: AnswerSpeed
    model: str
    reasoning_effort: str | None = None
    max_tokens: int | None = None  # None: the provider's configured limit


def supports_reasoning_effort(settings: Settings, model: str) -> bool:
    """Known to accept ``reasoning_effort``: Groq's gpt-oss models."""
    return settings.llm_provider == "groq" and "gpt-oss" in model.lower()


def plan_generation(settings: Settings, mode: AnswerSpeed) -> GenerationPlan:
    model = settings.llm_model or ""
    if mode == "fast":
        fast = settings.llm_fast_model or (
            GROQ_FAST_MODEL if settings.llm_provider == "groq" else model
        )
        return GenerationPlan("fast", fast)
    if mode == "deep":
        configured = settings.llm_deep_reasoning_effort
        effort: str | None
        if configured == "auto":
            effort = "high" if supports_reasoning_effort(settings, model) else None
        elif configured == "none":
            effort = None
        else:
            effort = configured
        if effort is None:
            return GenerationPlan("deep", model)
        return GenerationPlan("deep", model, effort, settings.llm_deep_max_output_tokens)
    return GenerationPlan("auto", model)


def provider_for(llm: LLMProvider, plan: GenerationPlan) -> LLMProvider:
    """``llm`` adjusted for the plan when the provider supports it (else unchanged)."""
    if plan.reasoning_effort is None and plan.max_tokens is None:
        return llm
    with_options = getattr(llm, "with_options", None)
    if with_options is None:
        return llm
    adjusted: LLMProvider = with_options(
        reasoning_effort=plan.reasoning_effort, max_tokens=plan.max_tokens
    )
    return adjusted
