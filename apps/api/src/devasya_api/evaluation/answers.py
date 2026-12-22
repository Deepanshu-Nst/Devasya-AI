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
import logging
import re
import time
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from devasya_ml.evaluation import EvalDataset, EvalQuery, load_split
from devasya_ml.evaluation.dataset import manifest_entry

from devasya_api.ask.events import DoneEvent, ErrorEvent
from devasya_api.ask.pipeline import AskDeps, run_ask
from devasya_api.core.config import Settings, get_settings
from devasya_api.evaluation import answer_scoring as scoring
from devasya_api.evaluation.infra import Engines, git_state, make_engines
from devasya_api.evaluation.seed import SeededWorkspace, index_workspace, seed_pages
from devasya_api.knowledge.providers import build_embedder, build_reranker
from devasya_api.llm.factory import build_llm_provider
from devasya_api.llm.protocols import ChatMessage, LLMProvider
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
    settings: Settings | None = None,
) -> scoring.AnswerReport:
    base = settings or get_settings()
    settings = base.model_copy(
        update={
            "embedding_provider": embedder_kind,
            "reranker_provider": "local" if rerank else "disabled",
        }
    )
    llm: LLMProvider | None
    if llm_mode == "mock":
        llm = MockEvalLLM()
    else:
        llm = build_llm_provider(settings)
        if llm is None:
            raise SystemExit("LLM_PROVIDER is disabled; configure it or use --llm mock")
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
        queries = list(dataset.queries)[offset:][:limit]
        injected = scoring.injected_block_keys(dataset)
        results = [
            scoring.score_query(q, await _ask_one(deps, seeded, q), injected) for q in queries
        ]
    finally:
        await engines.dispose()
    return _report(dataset, settings, llm_mode, embedder_kind, rerank, results)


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


def write(report: scoring.AnswerReport, reports_dir: Path) -> Path:
    target = reports_dir / report.run_id
    target.mkdir(parents=True, exist_ok=False)
    (target / "report.json").write_text(report.model_dump_json(indent=1) + "\n")
    (target / "report.md").write_text(scoring.render_markdown(report))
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
    args = parser.parse_args()
    report = asyncio.run(
        evaluate(
            args.database,
            llm_mode=args.llm,
            embedder_kind=args.embedder,
            rerank=not args.no_rerank,
            limit=args.limit,
            offset=args.offset,
        )
    )
    print(write(report, args.reports_dir or get_settings().eval_reports_dir))


if __name__ == "__main__":
    main()
