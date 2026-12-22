"""Live answer evaluation: request pacing and rate-limit header telemetry.

Real ``OpenAICompatibleProvider`` on an ``httpx.MockTransport`` (no network) and a patched
sleeper that records waits instead of sleeping.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import httpx
import pytest
from devasya_ml.evaluation import EvalQuery
from pydantic import SecretStr

from devasya_api.evaluation import answer_scoring as scoring
from devasya_api.evaluation.answers import GuardedEvalLLM, run_queries
from devasya_api.llm.errors import LLMError
from devasya_api.llm.openai_compatible import OpenAICompatibleProvider
from devasya_api.llm.protocols import ChatMessage

INTERVAL = 12.0
_OK = {
    "choices": [{"message": {"content": "Answer [S1].\nConfidence: high"}}],
    "usage": {"prompt_tokens": 100, "completion_tokens": 10},
}
_LIMITS_OK = {
    "x-ratelimit-limit-requests": "1000",
    "x-ratelimit-remaining-requests": "998",
    "x-ratelimit-reset-requests": "1m26s",
    "x-ratelimit-limit-tokens": "8000",
    "x-ratelimit-remaining-tokens": "7100",
    "x-ratelimit-reset-tokens": "6.7s",
    "x-request-id": "req_not_recorded",
    "set-cookie": "session=not-recorded",
}
_LIMITS_429 = {
    "retry-after": "7",
    "x-ratelimit-limit-tokens": "8000",
    "x-ratelimit-remaining-tokens": "0",
    "x-ratelimit-reset-tokens": "7.2s",
}


class Sleeper:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


def _guard(
    statuses: list[int], calls: list[int], *, interval: float = INTERVAL
) -> tuple[GuardedEvalLLM, Sleeper]:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        status = statuses[min(len(calls) - 1, len(statuses) - 1)]
        if status == 200:
            return httpx.Response(200, json=_OK, headers=_LIMITS_OK)
        return httpx.Response(status, json={"error": {"message": "x"}}, headers=_LIMITS_429)

    async def no_backoff(_: float) -> None:
        return None

    provider = OpenAICompatibleProvider(
        name="test",
        base_url="https://llm.invalid/v1",
        api_key=SecretStr("test-key"),
        max_retries=0,
        transport=httpx.MockTransport(handler),
        sleep=no_backoff,
    )
    sleeper = Sleeper()
    guard = GuardedEvalLLM(provider, request_interval_seconds=interval, sleep=sleeper)
    provider.response_hook = guard.record_headers
    return guard, sleeper


def _queries(n: int) -> list[EvalQuery]:
    return [
        EvalQuery.model_validate(
            {
                "id": f"q-{i:03d}",
                "text": f"question {i}",
                "type": "keyword",
                "answerable": True,
                "relevant_blocks": {"p.b": 2},
                "relevant_pages": ["p"],
                "expected_citations": ["p.b"],
            }
        )
        for i in range(n)
    ]


def _asker(
    guard: GuardedEvalLLM, refused: frozenset[str] = frozenset()
) -> Callable[[EvalQuery], Awaitable[scoring.QueryOutcome]]:
    """``_ask_one`` stand-in. Ids in ``refused`` abstain before generation (no provider
    call), like the Ask retrieval gate."""

    async def ask(query: EvalQuery) -> scoring.QueryOutcome:
        if query.id in refused:
            return scoring.QueryOutcome(query.id, True, "", [], [], 0, "none", 1.0)
        try:
            text = await guard.complete([ChatMessage(role="user", content="x")], model="m")
        except LLMError:
            return scoring.QueryOutcome(query.id, False, "", [], [], 0, "none", 1.0, failed=True)
        return scoring.QueryOutcome(query.id, False, text, ["p.b"], ["p.b"], 0, "high", 1.0)

    return ask


async def test_successful_responses_record_only_rate_limit_headers() -> None:
    calls: list[int] = []
    guard, _ = _guard([200], calls)
    await run_queries(_queries(2), _asker(guard), guard)

    records = guard.usage_summary()["rate_limit_headers"]
    assert [r["request"] for r in records] == [1, 2]
    assert all(r["http_status"] == 200 for r in records)
    assert records[0]["headers"] == {
        "x-ratelimit-limit-requests": "1000",
        "x-ratelimit-remaining-requests": "998",
        "x-ratelimit-reset-requests": "1m26s",
        "x-ratelimit-limit-tokens": "8000",
        "x-ratelimit-remaining-tokens": "7100",
        "x-ratelimit-reset-tokens": "6.7s",
    }  # x-request-id and set-cookie are not recorded


async def test_429_headers_are_recorded_and_the_run_aborts_immediately() -> None:
    calls: list[int] = []
    guard, sleeper = _guard([200, 429, 200], calls)
    outcomes, not_run = await run_queries(_queries(5), _asker(guard), guard)

    assert len(calls) == 2  # no retry, no further question
    assert [o.failed for o in outcomes] == [False, True]
    assert sleeper.waits == [INTERVAL]  # only before request 2; none after the abort
    assert not_run == ["q-002", "q-003", "q-004"]
    usage = guard.usage_summary()
    assert usage["aborted"] is True
    assert usage["abort_reason"] == {"request": 2, "code": "llm_rate_limited", "http_status": 429}
    last = usage["rate_limit_headers"][-1]
    assert last == {"request": 2, "http_status": 429, "headers": _LIMITS_429}


async def test_429_on_the_first_request_sends_nothing_else_and_never_waits() -> None:
    calls: list[int] = []
    guard, sleeper = _guard([429], calls)
    outcomes, not_run = await run_queries(_queries(3), _asker(guard), guard)

    assert len(calls) == 1
    assert sleeper.waits == []
    assert [o.failed for o in outcomes] == [True]
    assert not_run == ["q-001", "q-002"]
    assert guard.usage_summary()["rate_limit_headers"][0]["headers"]["retry-after"] == "7"


async def test_delay_only_between_provider_requests_not_for_refused_questions() -> None:
    calls: list[int] = []
    guard, sleeper = _guard([200], calls)
    refused = frozenset({"q-000", "q-002", "q-003"})
    outcomes, not_run = await run_queries(_queries(6), _asker(guard, refused), guard)

    # provider requests for q-001, q-004, q-005: no wait before the first, one before each other
    assert len(calls) == 3
    assert sleeper.waits == [INTERVAL, INTERVAL]
    assert guard.usage_summary()["paced_wait_seconds"] == 2 * INTERVAL
    assert not not_run
    assert [o.abstained for o in outcomes] == [True, False, True, True, False, False]


async def test_no_wait_when_pacing_is_not_requested() -> None:
    calls: list[int] = []
    guard, sleeper = _guard([200], calls, interval=0.0)
    await run_queries(_queries(3), _asker(guard), guard)
    assert len(calls) == 3
    assert sleeper.waits == []


async def test_partial_results_and_usage_survive_an_abort() -> None:
    calls: list[int] = []
    guard, sleeper = _guard([200, 200, 429], calls)
    outcomes, not_run = await run_queries(_queries(6), _asker(guard), guard)

    assert [o.failed for o in outcomes] == [False, False, True]
    assert [o.query_id for o in outcomes if not o.failed] == ["q-000", "q-001"]
    assert not_run == ["q-003", "q-004", "q-005"]
    usage = guard.usage_summary()
    assert usage["requests"] == 3
    assert usage["prompt_tokens"] == 200
    assert usage["completion_tokens"] == 20
    assert usage["paced_wait_seconds"] == 2 * INTERVAL
    assert [r["http_status"] for r in usage["rate_limit_headers"]] == [200, 200, 429]
    assert sleeper.waits == [INTERVAL, INTERVAL]


@pytest.mark.parametrize("status", [401, 402, 403, 500])
async def test_other_provider_errors_also_record_headers_and_abort(status: int) -> None:
    calls: list[int] = []
    guard, _ = _guard([status], calls)
    await run_queries(_queries(3), _asker(guard), guard)
    usage = guard.usage_summary()
    assert len(calls) == 1
    assert usage["aborted"] is True
    assert usage["rate_limit_headers"][0]["http_status"] == status
