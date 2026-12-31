"""Run one retrieval configuration over a query set against the real retrieval service."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from devasya_ml.evaluation.dataset import EvalQuery

from devasya_api.core.config import Settings
from devasya_api.db.rls import set_request_context
from devasya_api.evaluation.infra import Engines
from devasya_api.evaluation.seed import SeededWorkspace
from devasya_api.knowledge.providers import AsyncEmbedder, AsyncReranker
from devasya_api.retrieval import RetrievalResult, retrieve


@dataclass(frozen=True)
class SystemSpec:
    name: str
    description: str
    mode: Literal["hybrid", "lexical", "semantic"]
    rerank: bool = False
    embedder: str | None = None  # key into the loaded embedders
    reranker: str | None = None  # key into the loaded rerankers


@dataclass
class QueryRun:
    query_id: str
    ranking: list[str]  # block keys (source_block_id), best first
    top_rerank_score: float | None
    latency_ms: float
    lexical_candidates: int
    semantic_candidates: int
    fused_candidates: int
    reranked: bool
    timings_ms: dict[str, float] = field(default_factory=dict)


async def run_system(
    engines: Engines,
    seeded: SeededWorkspace,
    settings: Settings,
    queries: Sequence[EvalQuery],
    spec: SystemSpec,
    *,
    embedder: AsyncEmbedder | None,
    reranker: AsyncReranker | None,
    top_k: int,
) -> list[QueryRun]:
    sessions = engines.app_sessions()
    runs: list[QueryRun] = []

    async def one(query: str) -> tuple[float, RetrievalResult]:
        async with sessions() as session, session.begin():
            await set_request_context(session, seeded.user_id)
            started = time.perf_counter()
            result = await retrieve(
                session,
                user_id=seeded.user_id,
                workspace_id=seeded.workspace_id,
                query=query,
                top_k=top_k,
                mode=spec.mode,
                rerank=spec.rerank,
                embedder=embedder,
                reranker=reranker if spec.rerank else None,
                settings=settings,
            )
            return (time.perf_counter() - started) * 1000, result

    if queries:  # warm-up: first inference pays one-time costs (kernels, caches)
        await one(queries[0].text)
    for query in queries:
        elapsed, result = await one(query.text)
        keys = [r.source_block_id for r in result.results if r.source_block_id]
        scores = [r.rerank_score for r in result.results if r.rerank_score is not None]
        runs.append(
            QueryRun(
                query_id=query.id,
                ranking=keys,
                top_rerank_score=max(scores) if scores else None,
                latency_ms=elapsed,
                lexical_candidates=result.lexical_candidates,
                semantic_candidates=result.semantic_candidates,
                fused_candidates=result.fused_candidates,
                reranked=result.reranked,
                timings_ms=dict(result.timings_ms),
            )
        )
    return runs
