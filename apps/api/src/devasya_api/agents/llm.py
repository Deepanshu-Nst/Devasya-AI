"""LLM access for the planner, tool selector and summarizer.

* Strict JSON protocol: the reply must be one JSON object that validates against a pydantic
  model (unknown fields rejected). An invalid reply gets exactly one repair attempt; a second
  failure ends the run with ``llm_invalid_output``.
* Every provider request (retries and repairs included) is charged to the run's ``Meter``,
  which enforces the LLM-call, token and deadline limits.
* Retryable provider errors (429, timeout, 5xx; the M3 provider already retried inside one
  call) are retried up to ``AGENT_MAX_RETRIES`` with exponential backoff and jitter.
* Provider errors and replies are never logged: error classes and counts only.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from devasya_api.agents.limits import AgentRunError, Meter
from devasya_api.llm.errors import (
    LLMEmptyResponseError,
    LLMError,
    LLMRateLimitedError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from devasya_api.llm.protocols import ChatMessage, LLMProvider, TokenUsage, UsageAwareProvider

logger = logging.getLogger("devasya_api.agents.llm")

T = TypeVar("T", bound=BaseModel)

RETRYABLE_LLM_ERRORS = (
    LLMRateLimitedError,
    LLMTimeoutError,
    LLMUnavailableError,
    LLMEmptyResponseError,
)
_FENCE = re.compile(r"^```[A-Za-z0-9_-]*\s*|\s*```$")


def backoff_delay(attempt: int, *, base: float = 0.5, cap: float = 8.0, rng: float) -> float:
    """Exponential backoff with jitter in [50%, 100%] of ``min(cap, base * 2**attempt)``."""
    return min(cap, base * (2**attempt)) * (0.5 + 0.5 * rng)


def extract_json_object(text: str) -> dict[str, Any]:
    """The JSON object in a model reply (optionally fenced). Raises ``ValueError``."""
    body = _FENCE.sub("", text.strip()).strip()
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("reply is not a JSON object")
    try:
        value = json.loads(body[start : end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError("reply is not valid JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("reply is not a JSON object")  # noqa: TRY004 - caller expects ValueError
    return value


def _validation_summary(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors(include_input=False, include_url=False)[:5]:
        loc = ".".join(str(p) for p in err["loc"]) or "reply"
        parts.append(f"{loc}: {err['msg']}")
    return "; ".join(parts)[:400]


class AgentLLM:
    """Provider wrapper bound to one run's meter."""

    def __init__(
        self,
        provider: LLMProvider,
        model: str,
        meter: Meter,
        *,
        max_retries: int,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self._provider = provider
        self._model = model
        self._meter = meter
        self._max_retries = max_retries
        self._sleep = sleep
        self._rng = rng

    async def _complete(self, messages: list[ChatMessage]) -> str:
        """One provider request with usage accounting; retries retryable failures."""
        for attempt in range(self._max_retries + 1):
            self._meter.check_llm()
            try:
                text, usage = await self._request(messages)
            except RETRYABLE_LLM_ERRORS as exc:
                if attempt >= self._max_retries:
                    raise AgentRunError(exc.code, exc.message, retryable=True) from exc
                logger.info(
                    "llm call failed; retrying",
                    extra={"attempt": attempt + 1, "error_class": type(exc).__name__},
                )
                await self._sleep(backoff_delay(attempt, rng=self._rng()))
                continue
            except LLMError as exc:
                raise AgentRunError(exc.code, exc.message) from exc
            if usage is None:
                prompt = sum(len(m.content) for m in messages) // 4
                usage = TokenUsage(prompt_tokens=prompt, completion_tokens=len(text) // 4)
            self._meter.add_tokens(usage.prompt_tokens, usage.completion_tokens)
            return text
        raise AgentRunError("llm_unavailable", "The model is unavailable.", retryable=True)

    async def _request(self, messages: list[ChatMessage]) -> tuple[str, TokenUsage | None]:
        if isinstance(self._provider, UsageAwareProvider):
            return await self._provider.complete_with_usage(messages, model=self._model)
        return await self._provider.complete(messages, model=self._model), None

    async def text(self, system: str, user: str) -> str:
        """Plain completion (the summarizer validates its own JSON)."""
        return await self._complete(
            [ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)]
        )

    async def json_call(
        self,
        system: str,
        user: str,
        schema: type[T],
        *,
        check: Callable[[T], None] | None = None,
    ) -> T:
        """Reply validated against ``schema`` (and ``check``), with one repair attempt."""
        messages = [
            ChatMessage(role="system", content=system),
            ChatMessage(role="user", content=user),
        ]
        reply = await self._complete(messages)
        problem = ""
        for repair in (False, True):
            try:
                parsed = schema.model_validate(extract_json_object(reply))
                if check is not None:
                    check(parsed)
            except ValidationError as exc:
                problem = _validation_summary(exc)
            except ValueError as exc:
                problem = str(exc)[:400]
            else:
                return parsed
            if repair:
                break
            logger.info("llm reply rejected; one repair attempt", extra={"schema": schema.__name__})
            messages = [
                *messages,
                ChatMessage(role="assistant", content=reply[:4000]),
                ChatMessage(
                    role="user",
                    content=(
                        f"Your reply was rejected: {problem}\n"
                        "Reply again with ONLY one JSON object in the required format. "
                        "No prose, no code fences."
                    ),
                ),
            ]
            reply = await self._complete(messages)
        raise AgentRunError(
            "llm_invalid_output",
            "The model did not return a valid response after one repair attempt.",
        )
