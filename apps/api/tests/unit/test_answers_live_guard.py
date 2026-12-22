"""Live answer evaluation guard: one fatal provider error stops every further request.

The provider is the real ``OpenAICompatibleProvider`` on an ``httpx.MockTransport`` that
counts HTTP requests; no network is used.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import httpx
import pytest
from devasya_ml.evaluation import EvalQuery
from pydantic import SecretStr

from devasya_api.evaluation import answer_scoring as scoring
from devasya_api.evaluation.answers import (
    GuardedEvalLLM,
    ProviderAbortedError,
    run_queries,
    select_queries,
)
from devasya_api.llm.errors import LLMError
from devasya_api.llm.openai_compatible import OpenAICompatibleProvider
from devasya_api.llm.protocols import ChatMessage

_OK = {
    "choices": [{"message": {"content": "Answer [S1].\nConfidence: high"}}],
    "usage": {"prompt_tokens": 120, "completion_tokens": 9},
}


def _provider(statuses: list[int], calls: list[int]) -> OpenAICompatibleProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        status = statuses[min(len(calls) - 1, len(statuses) - 1)]
        if status == 200:
            return httpx.Response(200, json=_OK)
        return httpx.Response(status, json={"error": {"message": "provider body"}})

    return OpenAICompatibleProvider(
        name="test",
        base_url="https://llm.invalid/v1",
        api_key=SecretStr("test-key"),
        max_retries=0,
        transport=httpx.MockTransport(handler),
        sleep=_no_sleep,
    )


async def _no_sleep(_: float) -> None:
    return None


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


def _asker(guard: GuardedEvalLLM) -> Callable[[EvalQuery], Awaitable[scoring.QueryOutcome]]:
    """Stand-in for ``_ask_one``: one LLM call per question, failures become failed rows
    (as ``run_ask`` turns provider errors into an error event)."""

    async def ask(query: EvalQuery) -> scoring.QueryOutcome:
        try:
            text = await guard.complete([ChatMessage(role="user", content="x")], model="m")
        except LLMError:
            return scoring.QueryOutcome(query.id, False, "", [], [], 0, "none", 1.0, failed=True)
        return scoring.QueryOutcome(query.id, False, text, ["p.b"], ["p.b"], 0, "high", 1.0)

    return ask


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (429, "llm_rate_limited"),  # rate limit / quota exhausted
        (401, "llm_unavailable"),  # authentication
        (402, "llm_unavailable"),  # billing
        (403, "llm_unavailable"),  # permission / account disabled
        (503, "llm_unavailable"),  # retryable status, but retries are disabled
    ],
)
async def test_failed_first_request_prevents_every_later_request(status: int, code: str) -> None:
    calls: list[int] = []
    guard = GuardedEvalLLM(_provider([status, 200], calls))
    outcomes, not_run = await run_queries(_queries(5), _asker(guard), guard)

    assert len(calls) == 1  # exactly one HTTP request was sent, no retry, no next question
    assert guard.requests == 1
    assert [o.failed for o in outcomes] == [True]  # the partial result is kept
    assert not_run == ["q-001", "q-002", "q-003", "q-004"]
    assert guard.fatal == {"request": 1, "code": code, "http_status": status}
    summary = guard.usage_summary()
    assert summary["aborted"] is True
    assert summary["requests"] == 1


async def test_guard_refuses_calls_after_a_fatal_error_without_network() -> None:
    calls: list[int] = []
    guard = GuardedEvalLLM(_provider([429], calls))
    with pytest.raises(LLMError):
        await guard.complete([ChatMessage(role="user", content="x")], model="m")
    with pytest.raises(ProviderAbortedError):
        await guard.complete([ChatMessage(role="user", content="x")], model="m")
    assert len(calls) == 1
    assert guard.requests == 1


async def test_failure_mid_run_keeps_earlier_results_and_counts_tokens() -> None:
    calls: list[int] = []
    guard = GuardedEvalLLM(_provider([200, 200, 429, 200], calls))
    outcomes, not_run = await run_queries(_queries(5), _asker(guard), guard)

    assert len(calls) == 3
    assert [o.failed for o in outcomes] == [False, False, True]
    assert not_run == ["q-003", "q-004"]
    assert guard.prompt_tokens == 240
    assert guard.completion_tokens == 18
    assert guard.fatal is not None
    assert guard.fatal["http_status"] == 429


async def test_successful_run_is_not_aborted() -> None:
    calls: list[int] = []
    guard = GuardedEvalLLM(_provider([200], calls))
    outcomes, not_run = await run_queries(_queries(3), _asker(guard), guard)
    assert len(calls) == 3
    assert not not_run
    assert all(not o.failed for o in outcomes)
    assert guard.usage_summary()["aborted"] is False


def test_select_queries_by_ids_keeps_dataset_order_and_rejects_unknown_ids() -> None:
    qs = _queries(5)
    assert [q.id for q in select_queries(qs, query_ids=["q-003", "q-001"])] == ["q-001", "q-003"]
    assert [q.id for q in select_queries(qs, offset=1, limit=2)] == ["q-001", "q-002"]
    with pytest.raises(SystemExit):
        select_queries(qs, query_ids=["q-999"])
