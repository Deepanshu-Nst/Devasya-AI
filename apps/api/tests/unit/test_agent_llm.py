"""Strict JSON protocol, repair attempt, retry/backoff and accounting of ``AgentLLM``.

``QueueProvider`` is a deterministic fake: it replays queued replies or raises queued errors.
"""

# ruff: noqa: PT018
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from devasya_api.agents.limits import AgentRunError, LimitReachedError, Meter
from devasya_api.agents.llm import AgentLLM, backoff_delay, extract_json_object
from devasya_api.domain.agents import RunLimits
from devasya_api.llm.errors import (
    LLMNotConfiguredError,
    LLMRateLimitedError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from devasya_api.llm.protocols import ChatMessage, TokenUsage


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str


class QueueProvider:
    """FAKE provider. ``with_usage`` False mimics a provider that reports no usage."""

    name = "queue-fake"

    def __init__(self, *items: str | Exception, with_usage: bool = True) -> None:
        self.items = list(items)
        self.requests: list[list[ChatMessage]] = []
        self._with_usage = with_usage

    async def complete(self, messages: Sequence[ChatMessage], *, model: str) -> str:
        return (await self._next(messages))[0]

    async def _next(self, messages: Sequence[ChatMessage]) -> tuple[str, TokenUsage | None]:
        self.requests.append(list(messages))
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item, TokenUsage(prompt_tokens=10, completion_tokens=4) if self._with_usage else None

    async def complete_with_usage(
        self, messages: Sequence[ChatMessage], *, model: str
    ) -> tuple[str, TokenUsage | None]:
        return await self._next(messages)

    def stream(self, messages: Sequence[ChatMessage], *, model: str) -> Any:
        raise NotImplementedError

    def stream_with_usage(self, messages: Sequence[ChatMessage], *, model: str) -> Any:
        raise NotImplementedError


def build(
    provider: Any, *, max_retries: int = 2, **limits: Any
) -> tuple[AgentLLM, Meter, list[float]]:
    base = {
        "max_steps": 5,
        "max_tool_calls": 5,
        "max_llm_calls": 10,
        "token_budget": 10_000,
        "max_external_calls": 1,
        "timeout_seconds": 60,
        "max_retries": max_retries,
    }
    base.update(limits)
    meter = Meter.new(RunLimits.model_validate(base), None)
    sleeps: list[float] = []

    async def sleep(delay: float) -> None:
        sleeps.append(delay)

    return (
        AgentLLM(provider, "m", meter, max_retries=max_retries, sleep=sleep, rng=lambda: 1.0),
        meter,
        sleeps,
    )


def test_extract_json_object_handles_fences_and_prose() -> None:
    assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json_object('Sure! {"a": {"b": 2}} done') == {"a": {"b": 2}}
    for bad in ("no json", '{"a": ', "[1, 2]", ""):
        with pytest.raises(ValueError):  # noqa: PT011 - message text is not the contract
            extract_json_object(bad)


async def test_valid_reply_is_parsed_and_accounted() -> None:
    llm, meter, _ = build(QueueProvider('{"answer": "hi"}'))
    result = await llm.json_call("sys", "user", Reply)
    assert result.answer == "hi"
    assert meter.snapshot()["llm_calls"] == 1
    assert (meter.snapshot()["prompt_tokens"], meter.snapshot()["completion_tokens"]) == (10, 4)


async def test_tokens_are_estimated_when_the_provider_reports_none() -> None:
    llm, meter, _ = build(QueueProvider('{"answer": "hi"}', with_usage=False))
    await llm.json_call("s" * 400, "u" * 400, Reply)
    assert meter.snapshot()["prompt_tokens"] == 200
    assert meter.snapshot()["completion_tokens"] > 0


async def test_one_repair_attempt_with_the_error_but_not_the_input() -> None:
    provider = QueueProvider('{"answer": 5, "secret": "doc text"}', '{"answer": "fixed"}')
    llm, meter, _ = build(provider)
    assert (await llm.json_call("sys", "user", Reply)).answer == "fixed"
    assert meter.snapshot()["llm_calls"] == 2
    repair = provider.requests[1]
    assert [m.role for m in repair] == ["system", "user", "assistant", "user"]
    assert "rejected" in repair[-1].content
    assert "doc text" not in repair[-1].content  # pydantic input values are not echoed back


async def test_second_invalid_reply_fails_with_a_clear_error() -> None:
    provider = QueueProvider("nope", "still nope", '{"answer": "never asked"}')
    llm, _, _ = build(provider)
    with pytest.raises(AgentRunError) as err:
        await llm.json_call("sys", "user", Reply)
    assert err.value.code == "llm_invalid_output"
    assert err.value.retryable is False
    assert len(provider.requests) == 2  # exactly one repair attempt


async def test_semantic_check_failure_triggers_the_repair() -> None:
    def check(reply: Reply) -> None:
        if reply.answer == "bad":
            raise ValueError("answer must not be 'bad'")

    provider = QueueProvider('{"answer": "bad"}', '{"answer": "good"}')
    llm, _, _ = build(provider)
    assert (await llm.json_call("s", "u", Reply, check=check)).answer == "good"
    assert "answer must not be 'bad'" in provider.requests[1][-1].content


async def test_retryable_errors_back_off_exponentially_with_jitter_then_succeed() -> None:
    provider = QueueProvider(LLMRateLimitedError(), LLMTimeoutError(), '{"answer": "ok"}')
    llm, meter, sleeps = build(provider)
    assert (await llm.json_call("s", "u", Reply)).answer == "ok"
    assert sleeps == [0.5, 1.0]  # rng=1.0 -> full delay: base * 2**attempt
    assert meter.snapshot()["llm_calls"] == 3  # every provider request counts


async def test_retries_are_bounded_and_error_is_retryable() -> None:
    provider = QueueProvider(*[LLMUnavailableError() for _ in range(5)])
    llm, _, sleeps = build(provider, max_retries=2)
    with pytest.raises(AgentRunError) as err:
        await llm.json_call("s", "u", Reply)
    assert err.value.code == "llm_unavailable"
    assert err.value.retryable is True
    assert len(provider.requests) == 3
    assert len(sleeps) == 2


async def test_non_retryable_llm_errors_fail_at_once() -> None:
    provider = QueueProvider(LLMNotConfiguredError(), '{"answer": "x"}')
    llm, _, sleeps = build(provider)
    with pytest.raises(AgentRunError) as err:
        await llm.json_call("s", "u", Reply)
    assert err.value.code == "llm_not_configured"
    assert sleeps == [] and len(provider.requests) == 1


async def test_llm_call_and_token_limits_apply_to_retries_and_repairs() -> None:
    provider = QueueProvider("bad", '{"answer": "x"}')
    llm, _, _ = build(provider, max_llm_calls=1)
    with pytest.raises(LimitReachedError) as err:  # the repair would be call number 2
        await llm.json_call("s", "u", Reply)
    assert err.value.limit == "llm_calls"

    llm, meter, _ = build(QueueProvider('{"answer": "x"}'), token_budget=5)
    meter.add_tokens(5, 0)
    with pytest.raises(LimitReachedError) as err:
        await llm.json_call("s", "u", Reply)
    assert err.value.limit == "token_budget"


def test_backoff_delay_is_exponential_capped_and_jittered() -> None:
    assert backoff_delay(0, rng=1.0) == 0.5
    assert backoff_delay(3, rng=1.0) == 4.0
    assert backoff_delay(10, rng=1.0) == 8.0
    assert backoff_delay(2, rng=0.0) == 1.0  # jitter spans [50%, 100%]
