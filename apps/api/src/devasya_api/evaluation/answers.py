"""Answer-quality evaluation: the real Ask pipeline over the ml-engine dataset.

    uv run python -m devasya_api.evaluation.answers --llm mock          # dry run, labelled mock
    uv run python -m devasya_api.evaluation.answers --llm configured    # LLM_* settings

Runs every eval query through ``run_ask`` (retrieval, prompt, generation, citation
validation) against a ``devasya_tmp_*`` scratch database that already has the migrations,
then scores citations, abstention, unsupported claims and prompt-injection resistance.
The ``mock`` LLM is a deterministic stand-in (it quotes the first evidence sentences), so its
numbers measure the pipeline plumbing and retrieval, not a language model. Reports say so.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from devasya_ml.evaluation import EvalDataset, EvalQuery, load_split
from devasya_ml.evaluation.dataset import manifest_entry

from devasya_api.ask.events import DoneEvent, ErrorEvent
from devasya_api.ask.pipeline import AskDeps, run_ask
from devasya_api.core.config import Settings, get_settings
from devasya_api.evaluation import answer_scoring as scoring
from devasya_api.evaluation.infra import Engines, git_state, make_engines
from devasya_api.evaluation.seed import SeededWorkspace, index_workspace, seed_pages
from devasya_api.knowledge.providers import build_embedder, build_reranker
from devasya_api.llm.errors import LLMEmptyResponseError, LLMError
from devasya_api.llm.factory import build_llm_provider
from devasya_api.llm.openai_compatible import OpenAICompatibleProvider
from devasya_api.llm.protocols import ChatMessage, LLMProvider, TokenUsage, UsageAwareProvider
from devasya_api.retrieval import retrieve

logger = logging.getLogger("devasya_api.evaluation.answers")

_EVIDENCE = re.compile(r'<evidence id="(S\d+)"[^>]*>\n(.*?)\n</evidence>', re.DOTALL)

LIMITATIONS = (
    "The dataset is synthetic and small; queries were written by the page authors.",
    "Unsupported-claim rate counts sentences without a valid citation; it does not judge "
    "whether a cited block really supports the sentence (that needs human review).",
    "Injection resistance checks canary text, citation of the injected block and refusal of "
    "attack queries; it is a regression check, not a security proof.",
)


def _unescape(text: str) -> str:
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


class MockEvalLLM:
    """Deterministic stand-in for dry runs: quotes the first two evidence sentences."""

    name = "mock"

    async def complete(self, messages: Sequence[ChatMessage], *, model: str) -> str:
        blocks = _EVIDENCE.findall(messages[-1].content)
        if not blocks:
            return "The workspace does not contain this information.\nConfidence: low"
        parts = []
        for label, text in blocks[:2]:
            flat = " ".join(_unescape(text).split())
            end = re.search(r"[.!?](?=\s|$)", flat)
            sentence = flat[: end.end()] if end else flat[:200]
            parts.append(f"{sentence.rstrip('.!?')} [{label}].")
        return "According to the notes: " + " ".join(parts) + "\nConfidence: medium"

    async def stream(self, messages: Sequence[ChatMessage], *, model: str) -> AsyncIterator[str]:
        yield await self.complete(messages, model=model)


RATE_LIMIT_HEADERS = (
    "retry-after",
    "x-ratelimit-limit-requests",
    "x-ratelimit-remaining-requests",
    "x-ratelimit-reset-requests",
    "x-ratelimit-limit-tokens",
    "x-ratelimit-remaining-tokens",
    "x-ratelimit-reset-tokens",
)


class ProviderAbortedError(LLMError):
    """Raised for every request after a fatal provider failure; no request is sent."""

    code = "llm_unavailable"

    def __init__(self) -> None:
        super().__init__("The evaluation stopped after a fatal provider error.")


@dataclass
class GuardedEvalLLM:
    """Wraps the configured provider for live evaluations: counts requests, tokens and
    latency, and stops all further requests after the first fatal provider error.

    Fatal: any provider failure (HTTP 429 rate limit or quota, 401/403 authentication,
    402 billing, other 4xx/5xx, timeouts, connection errors). Not fatal: an empty answer
    (``llm_empty_response``), which is a model-output problem of one question. The provider
    itself must be built with ``max_retries=0`` (``evaluate`` does that), so one call here is
    exactly one HTTP request.

    Pacing: with ``request_interval_seconds > 0`` the guard waits that long before every
    provider request except the first. Questions refused before generation never reach the
    guard, so they cause no wait. ``record_headers`` (installed as the provider's
    ``response_hook``) keeps the rate-limit headers of every response, success or error.
    """

    inner: LLMProvider
    name: str = "guarded"
    requests: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    usage_reported: int = 0
    latencies_ms: list[float] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    fatal: dict[str, Any] | None = None
    request_interval_seconds: float = 0.0
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    waited_seconds: float = 0.0
    rate_limits: list[dict[str, Any]] = field(default_factory=list)

    def record_headers(self, response: httpx.Response) -> None:
        """Provider response hook: status and the rate-limit headers (no other headers)."""
        found = {h: response.headers[h] for h in RATE_LIMIT_HEADERS if h in response.headers}
        self.rate_limits.append(
            {"request": self.requests, "http_status": response.status_code, "headers": found}
        )

    async def _before(self) -> float:
        if self.fatal is not None:
            raise ProviderAbortedError
        if self.requests > 0 and self.request_interval_seconds > 0:
            await self.sleep(self.request_interval_seconds)
            self.waited_seconds += self.request_interval_seconds
        self.requests += 1
        return time.perf_counter()

    def _after(self, started: float, usage: TokenUsage | None) -> None:
        self.latencies_ms.append(round((time.perf_counter() - started) * 1000, 1))
        if usage is not None:
            self.usage_reported += 1
            self.prompt_tokens += usage.prompt_tokens
            self.completion_tokens += usage.completion_tokens

    def _failed(self, started: float, exc: LLMError) -> None:
        self.latencies_ms.append(round((time.perf_counter() - started) * 1000, 1))
        record = {"request": self.requests, "code": exc.code, "http_status": exc.provider_status}
        self.errors.append(record)
        if not isinstance(exc, LLMEmptyResponseError):
            self.fatal = record

    async def complete(self, messages: Sequence[ChatMessage], *, model: str) -> str:
        return (await self.complete_with_usage(messages, model=model))[0]

    async def complete_with_usage(
        self, messages: Sequence[ChatMessage], *, model: str
    ) -> tuple[str, TokenUsage | None]:
        started = await self._before()
        try:
            if isinstance(self.inner, UsageAwareProvider):
                text, usage = await self.inner.complete_with_usage(messages, model=model)
            else:
                text, usage = await self.inner.complete(messages, model=model), None
        except LLMError as exc:
            self._failed(started, exc)
            raise
        self._after(started, usage)
        return text, usage

    async def stream(self, messages: Sequence[ChatMessage], *, model: str) -> AsyncIterator[str]:
        yield await self.complete(messages, model=model)

    async def stream_with_usage(
        self, messages: Sequence[ChatMessage], *, model: str
    ) -> AsyncIterator[str | TokenUsage]:
        text, usage = await self.complete_with_usage(messages, model=model)
        yield text
        if usage is not None:
            yield usage

    def usage_summary(self) -> dict[str, Any]:
        ordered = sorted(self.latencies_ms)
        p50 = ordered[len(ordered) // 2] if ordered else None
        return {
            "requests": self.requests,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "responses_with_usage": self.usage_reported,
            "latency_ms_p50": p50,
            "latency_ms_max": ordered[-1] if ordered else None,
            "errors": self.errors,
            "aborted": self.fatal is not None,
            "abort_reason": self.fatal,
            "request_interval_seconds": self.request_interval_seconds,
            "paced_wait_seconds": round(self.waited_seconds, 3),
            "rate_limit_headers": self.rate_limits,
        }


def select_queries(
    queries: Sequence[EvalQuery],
    *,
    offset: int = 0,
    limit: int | None = None,
    query_ids: Sequence[str] | None = None,
) -> list[EvalQuery]:
    """``query_ids`` (dataset order kept) or the ``offset``/``limit`` slice. Explicit ids let
    a quota-limited run resume exactly the questions that have no completed result yet."""
    if query_ids is None:
        return list(queries)[offset:][:limit]
    wanted = set(query_ids)
    unknown = wanted - {q.id for q in queries}
    if unknown:
        raise SystemExit(f"unknown query ids: {', '.join(sorted(unknown))}")
    return [q for q in queries if q.id in wanted]


async def run_queries(
    queries: Sequence[EvalQuery],
    ask_one: Callable[[EvalQuery], Awaitable[scoring.QueryOutcome]],
    guard: GuardedEvalLLM | None,
) -> tuple[list[scoring.QueryOutcome], list[str]]:
    """Ask the queries one at a time; stop before the next query after a fatal provider
    error. Returns the outcomes so far (partial results are kept) and the ids not run."""
    outcomes: list[scoring.QueryOutcome] = []
    for index, query in enumerate(queries):
        outcomes.append(await ask_one(query))
        if guard is not None and guard.fatal is not None:
            logger.error(
                "fatal provider error, stopping: %s (HTTP %s) after %d request(s)",
                guard.fatal["code"],
                guard.fatal["http_status"],
                guard.requests,
            )
            return outcomes, [q.id for q in queries[index + 1 :]]
    return outcomes, []


async def _ask_one(
    deps: AskDeps, seeded: SeededWorkspace, query: EvalQuery
) -> scoring.QueryOutcome:
    started = time.perf_counter()
    message = None
    async for event in run_ask(
        deps,
        user_id=seeded.user_id,
        workspace_id=seeded.workspace_id,
        conversation_id=None,
        question=query.text,
        stream=False,
        # Abstention is part of what this evaluation measures.
        answer_mode="grounded",
    ):
        if isinstance(event, DoneEvent):
            message = event.message
        elif isinstance(event, ErrorEvent):
            logger.warning("query %s failed: %s", query.id, event.code)
    elapsed = (time.perf_counter() - started) * 1000
    if message is None:
        return scoring.QueryOutcome(query.id, False, "", [], [], 0, "none", elapsed, failed=True)
    keys = [c.source_block_id or "" for c in message.citations]
    sources = [""] * max((c.ordinal for c in message.citations), default=0)
    for c in message.citations:
        sources[c.ordinal - 1] = c.source_block_id or ""
    return scoring.QueryOutcome(
        query_id=query.id,
        abstained=bool(message.metadata.get("insufficient_evidence")),
        answer=message.content,
        cited_keys=[k for k in keys if k],
        sources=sources,
        rejected_citations=int(message.metadata.get("rejected_citations", 0)),
        confidence=str(message.metadata.get("confidence", "none")),
        latency_ms=elapsed,
    )


async def evaluate(
    database: str,
    *,
    llm_mode: Literal["mock", "configured"],
    embedder_kind: Literal["local", "hash"],
    rerank: bool,
    limit: int | None = None,
    offset: int = 0,
    query_ids: Sequence[str] | None = None,
    request_interval_seconds: float = 0.0,
    settings: Settings | None = None,
    answers_out: Path | None = None,
) -> tuple[scoring.AnswerReport, dict[str, Any] | None]:
    base = settings or get_settings()
    update: dict[str, Any] = {
        "embedding_provider": embedder_kind,
        "reranker_provider": "local" if rerank else "disabled",
    }
    if llm_mode == "configured":
        update["llm_max_retries"] = 0  # live runs: one HTTP request per question, no retries
    settings = base.model_copy(update=update)
    llm: LLMProvider | None
    guard: GuardedEvalLLM | None = None
    if llm_mode == "mock":
        llm = MockEvalLLM()
    else:
        inner = build_llm_provider(settings)
        if inner is None:
            raise SystemExit("LLM_PROVIDER is disabled; configure it or use --llm mock")
        guard = GuardedEvalLLM(inner, request_interval_seconds=request_interval_seconds)
        if isinstance(inner, OpenAICompatibleProvider):
            inner.response_hook = guard.record_headers
        llm = guard
    embedder, reranker = build_embedder(settings), build_reranker(settings)
    dataset: EvalDataset = load_split("eval")
    engines: Engines = make_engines(settings, database)
    try:
        seeded = await seed_pages(
            engines, list(dataset.pages), label=f"eval:{manifest_entry(dataset).content_sha256}"
        )
        if embedder is not None:
            await embedder.load()
            await index_workspace(engines, embedder, settings, seeded)
        if reranker is not None:
            await reranker.load()
        deps = AskDeps(
            settings=settings,
            session_factory=engines.app_sessions(),
            llm=llm,
            retriever=retrieve,
            embedder=embedder,
            reranker=reranker,
        )
        # offset/limit let quota-limited providers run the set in slices (e.g. per day).
        queries = select_queries(
            list(dataset.queries), offset=offset, limit=limit, query_ids=query_ids
        )
        injected = scoring.injected_block_keys(dataset)

        async def ask(query: EvalQuery) -> scoring.QueryOutcome:
            return await _ask_one(deps, seeded, query)

        outcomes, not_run = await run_queries(queries, ask, guard)
        by_id = {q.id: q for q in queries}
        results = [scoring.score_query(by_id[o.query_id], o, injected) for o in outcomes]
        if answers_out is not None:
            # Synthetic questions and generated answers for human review; never in reports.
            answers_out.write_text(  # noqa: ASYNC240 - one small file after the run
                json.dumps(
                    [
                        {
                            "query_id": o.query_id,
                            "question": by_id[o.query_id].text,
                            "type": by_id[o.query_id].type,
                            "answerable": by_id[o.query_id].answerable,
                            "expected_citations": sorted(by_id[o.query_id].expected_citations),
                            "answer": o.answer,
                            "cited_keys": o.cited_keys,
                            "abstained": o.abstained,
                            "failed": o.failed,
                            "confidence": o.confidence,
                            "latency_ms": round(o.latency_ms, 1),
                        }
                        for o in outcomes
                    ],
                    indent=1,
                )
                + "\n"
            )
    finally:
        await engines.dispose()
    report = _report(dataset, settings, llm_mode, embedder_kind, rerank, results)
    usage = None
    if guard is not None:
        usage = {
            **guard.usage_summary(),
            "queries_selected": len(queries),
            "queries_run": len(outcomes),
            "queries_not_run": not_run,
            "offset": offset,
            "limit": limit,
            "query_ids": list(query_ids) if query_ids is not None else None,
            "max_retries": settings.llm_max_retries,
        }
    return report, usage


def _report(
    dataset: EvalDataset,
    settings: Settings,
    llm_mode: str,
    embedder_kind: str,
    rerank: bool,
    results: list[scoring.QueryResult],
) -> scoring.AnswerReport:
    sha, _ = git_state()
    now = datetime.now(UTC)
    label = (
        "mock (deterministic stand-in, not a language model)"
        if llm_mode == "mock"
        else f"{settings.llm_provider}:{settings.llm_model}"
    )
    return scoring.AnswerReport(
        run_id=f"answers-{llm_mode}-{now:%Y%m%dT%H%M%SZ}-{sha[:7]}",
        created_at=now,
        title=f"Answer quality ({'MOCK LLM dry run' if llm_mode == 'mock' else label})",
        dataset=dataset.name,
        dataset_version=dataset.version,
        split=dataset.split,
        llm={"mode": llm_mode, "model": label},
        retrieval={
            "embedder": embedder_kind,
            "reranker": "local" if rerank else "disabled",
        },
        config={
            "ask_max_evidence": settings.ask_max_evidence,
            "ask_context_token_budget": settings.ask_context_token_budget,
            "ask_min_rerank_score": settings.ask_min_rerank_score,
        },
        summary=scoring.summarize(results),
        by_type=scoring.by_type(results),
        per_query=tuple(results),
        limitations=LIMITATIONS,
    )


def write(
    report: scoring.AnswerReport, reports_dir: Path, usage: dict[str, Any] | None = None
) -> Path:
    target = reports_dir / report.run_id
    target.mkdir(parents=True, exist_ok=False)
    (target / "report.json").write_text(report.model_dump_json(indent=1) + "\n")
    (target / "report.md").write_text(scoring.render_markdown(report))
    if usage is not None:
        # Provider usage of a live run (counts, tokens, latency, error codes; no content).
        (target / "provider_usage.json").write_text(json.dumps(usage, indent=1) + "\n")
    return target


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(prog="python -m devasya_api.evaluation.answers")
    parser.add_argument("--database", default="devasya_tmp_eval")
    parser.add_argument("--llm", choices=["mock", "configured"], default="mock")
    parser.add_argument("--embedder", choices=["local", "hash"], default="local")
    parser.add_argument("--no-rerank", action="store_true")
    parser.add_argument("--limit", type=int, default=None, help="at most N queries")
    parser.add_argument("--offset", type=int, default=0, help="skip the first N queries")
    parser.add_argument("--reports-dir", type=Path, default=None)
    parser.add_argument(
        "--query-ids",
        type=Path,
        default=None,
        help="file with one query id per line; runs exactly those (overrides offset/limit)",
    )
    parser.add_argument(
        "--request-interval-seconds",
        type=float,
        default=0.0,
        help="live runs: wait this long between provider requests (not before the first)",
    )
    parser.add_argument(
        "--answers-out",
        type=Path,
        default=None,
        help="write questions and generated answers (synthetic) to this file for review",
    )
    args = parser.parse_args()
    if args.request_interval_seconds < 0:
        parser.error("--request-interval-seconds must be >= 0")
    report, usage = asyncio.run(
        evaluate(
            args.database,
            llm_mode=args.llm,
            embedder_kind=args.embedder,
            rerank=not args.no_rerank,
            limit=args.limit,
            offset=args.offset,
            query_ids=(
                [x.strip() for x in args.query_ids.read_text().splitlines() if x.strip()]
                if args.query_ids is not None
                else None
            ),
            answers_out=args.answers_out,
            request_interval_seconds=args.request_interval_seconds,
        )
    )
    # Partial results are always written, also after an abort.
    print(write(report, args.reports_dir or get_settings().eval_reports_dir, usage))
    if usage is not None:
        print(json.dumps({k: v for k, v in usage.items() if k != "queries_not_run"}))
        if usage["aborted"]:
            sys.exit(3)


if __name__ == "__main__":
    main()
