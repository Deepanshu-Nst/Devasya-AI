"""Hybrid retrieval service (contract section 6).

Lexical (PostgreSQL FTS) and semantic (pgvector) candidates are fused with Reciprocal Rank
Fusion, then the top fused candidates are optionally reranked by a Cross-Encoder. All SQL
runs on the caller's tenant session (RLS) with explicit workspace filters. Query text and
block text never reach logs or span attributes.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.core.config import Settings, get_settings
from devasya_api.core.errors import (
    AppError,
    InvalidPageFilterError,
    RetrievalTimeoutError,
    SemanticSearchUnavailableError,
)
from devasya_api.domain.roles import Permission
from devasya_api.knowledge.providers import AsyncEmbedder, AsyncReranker
from devasya_api.retrieval import sql
from devasya_api.retrieval.rrf import reciprocal_rank_fusion
from devasya_api.retrieval.types import RetrievalResult, RetrievedBlock
from devasya_api.services.access import require_permission

logger = logging.getLogger("devasya_api.retrieval")

MAX_QUERY_CHARS = 500
MAX_TOP_K = 50
MAX_PAGE_IDS = 50
MAX_RERANK_PASSAGE_CHARS = 2000
_EF_SEARCH_MIN = 100
_EF_SEARCH_MAX = 1000

Mode = Literal["hybrid", "lexical", "semantic"]
Stage = Literal["retrieving", "reranking"]
StageCallback = Callable[[Stage], Awaitable[None] | None]


async def _notify(on_stage: StageCallback | None, stage: Stage) -> None:
    """Report that ``stage`` starts. A failing callback must never fail the retrieval."""
    if on_stage is None:
        return
    try:
        pending = on_stage(stage)
        if pending is not None:
            await pending
    except Exception:  # noqa: BLE001 - progress reporting must not fail retrieval
        logger.warning("retrieval stage callback failed", extra={"stage": stage})


class InvalidQueryError(AppError):
    code = "validation_error"
    status_code = 422

    def __init__(self, message: str) -> None:
        super().__init__(message)


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 3)


def vector_literal(vector: Sequence[float]) -> str:
    """pgvector text form, e.g. ``[0.1,0.2]``."""
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def rerank_passage(page_title: str, heading_context: str, text: str) -> str:
    parts = [part for part in (page_title, heading_context, text) if part]
    return "\n".join(parts)[:MAX_RERANK_PASSAGE_CHARS]


async def retrieve(
    session: AsyncSession,
    *,
    user_id: UUID,
    workspace_id: UUID,
    query: str,
    top_k: int,
    page_ids: Sequence[UUID] | None = None,
    mode: Mode = "hybrid",
    rerank: bool = True,
    embedder: AsyncEmbedder | None = None,
    reranker: AsyncReranker | None = None,
    settings: Settings | None = None,
    on_stage: StageCallback | None = None,
) -> RetrievalResult:
    """Retrieve the best blocks of ``workspace_id`` for ``query``.

    ``embedder``/``reranker`` are the configured providers (``None`` = disabled; the stage is
    skipped and reported). Raises ``NotFoundError`` for non-members, 422 for bad input,
    ``RetrievalTimeoutError`` after ``settings.retrieval_timeout_seconds``.
    """
    settings = settings or get_settings()
    text_query = query.strip()
    if not text_query or len(text_query) > MAX_QUERY_CHARS:
        raise InvalidQueryError(f"query must be 1 to {MAX_QUERY_CHARS} characters")
    if not 1 <= top_k <= MAX_TOP_K:
        raise InvalidQueryError(f"top_k must be 1 to {MAX_TOP_K}")
    if page_ids is not None and len(page_ids) > MAX_PAGE_IDS:
        raise InvalidQueryError(f"page_ids has at most {MAX_PAGE_IDS} entries")
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    try:
        async with asyncio.timeout(settings.retrieval_timeout_seconds):
            return await _retrieve(
                session,
                workspace_id=workspace_id,
                query=text_query,
                top_k=top_k,
                page_ids=list(dict.fromkeys(page_ids)) if page_ids else None,
                mode=mode,
                rerank=rerank,
                embedder=embedder,
                reranker=reranker,
                settings=settings,
                on_stage=on_stage,
            )
    except TimeoutError:
        logger.warning("retrieval timed out", extra={"workspace_id": str(workspace_id)})
        raise RetrievalTimeoutError from None


async def _retrieve(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    query: str,
    top_k: int,
    page_ids: list[UUID] | None,
    mode: Mode,
    rerank: bool,
    embedder: AsyncEmbedder | None,
    reranker: AsyncReranker | None,
    settings: Settings,
    on_stage: StageCallback | None = None,
) -> RetrievalResult:
    await _notify(on_stage, "retrieving")
    started = time.perf_counter()
    timings: dict[str, float] = {
        "lexical": 0.0,
        "semantic": 0.0,
        "embed_query": 0.0,
        "rerank": 0.0,
        "total": 0.0,
    }
    if page_ids is not None:
        valid = {
            row[0]
            for row in await session.execute(
                sql.VALID_PAGES, {"workspace_id": workspace_id, "ids": page_ids}
            )
        }
        if len(valid) != len(page_ids):
            raise InvalidPageFilterError

    lexical_ids: list[UUID] = []
    if mode in ("hybrid", "lexical"):
        t = time.perf_counter()
        lexical_ids = [
            row[0]
            for row in await session.execute(
                sql.LEXICAL,
                {
                    "query": query,
                    "workspace_id": workspace_id,
                    "page_ids": page_ids,
                    "limit": settings.retrieval_lexical_candidates,
                },
            )
        ]
        timings["lexical"] = _ms(t)

    semantic_ids: list[UUID] = []
    semantic_available = False
    if mode in ("hybrid", "semantic"):
        semantic_ids, semantic_available = await _semantic(
            session, workspace_id, query, page_ids, mode, embedder, settings, timings
        )

    rankings: dict[str, list[UUID]] = {}
    if mode in ("hybrid", "lexical"):
        rankings["lexical"] = lexical_ids
    if semantic_available:
        rankings["semantic"] = semantic_ids
    fused = reciprocal_rank_fusion(rankings, k=settings.retrieval_rrf_k)

    do_rerank = rerank and reranker is not None
    take = max(top_k, settings.retrieval_rerank_candidates) if do_rerank else top_k
    selected = fused[:take]
    rows: dict[UUID, Any] = {}
    if selected:
        fetched = await session.execute(
            sql.CANDIDATES,
            {"workspace_id": workspace_id, "ids": [item.block_id for item in selected]},
        )
        rows = {row.block_id: row for row in fetched}
    # A block can vanish between the ranking and the fetch (concurrent re-projection).
    selected = [item for item in selected if item.block_id in rows]

    scores: dict[UUID, float] = {}
    reranked = False
    if do_rerank and reranker is not None and selected:
        await _notify(on_stage, "reranking")
        t = time.perf_counter()
        head = selected[: settings.retrieval_rerank_candidates]
        try:
            values = await reranker.score(
                query,
                [
                    rerank_passage(
                        rows[i.block_id].page_title,
                        rows[i.block_id].heading_context,
                        rows[i.block_id].text,
                    )
                    for i in head
                ],
            )
            scores = {item.block_id: value for item, value in zip(head, values, strict=True)}
            reranked = True
        except Exception:
            logger.exception("rerank failed; keeping fused order")
        timings["rerank"] = _ms(t)

    if reranked:
        head_ids = {i.block_id for i in selected[: settings.retrieval_rerank_candidates]}
        head_sorted = sorted(
            (i for i in selected if i.block_id in head_ids),
            key=lambda i: (-scores[i.block_id], -i.score, i.block_id.int),
        )
        ordered = head_sorted + [i for i in selected if i.block_id not in head_ids]
    else:
        ordered = selected

    results = [
        RetrievedBlock(
            block_id=item.block_id,
            source_block_id=rows[item.block_id].source_block_id,
            page_id=rows[item.block_id].page_id,
            page_title=rows[item.block_id].page_title,
            heading_path=list(rows[item.block_id].heading_path),
            block_type=rows[item.block_id].block_type,
            text=rows[item.block_id].text,
            source_revision=rows[item.block_id].source_revision,
            lexical_rank=item.ranks.get("lexical"),
            semantic_rank=item.ranks.get("semantic"),
            rrf_score=item.score,
            rerank_score=scores.get(item.block_id),
            rank=position,
        )
        for position, item in enumerate(ordered[:top_k], start=1)
    ]
    timings["total"] = _ms(started)
    logger.info(
        "retrieval completed",
        extra={
            "workspace_id": str(workspace_id),
            "mode": mode,
            "query_chars": len(query),
            "lexical": len(lexical_ids),
            "semantic": len(semantic_ids),
            "fused": len(fused),
            "results": len(results),
            "reranked": reranked,
            "total_ms": timings["total"],
        },
    )
    return RetrievalResult(
        results=results,
        lexical_candidates=len(lexical_ids),
        semantic_candidates=len(semantic_ids),
        fused_candidates=len(fused),
        reranked=reranked,
        semantic_available=semantic_available,
        timings_ms=timings,
    )


async def _semantic(
    session: AsyncSession,
    workspace_id: UUID,
    query: str,
    page_ids: list[UUID] | None,
    mode: Mode,
    embedder: AsyncEmbedder | None,
    settings: Settings,
    timings: dict[str, float],
) -> tuple[list[UUID], bool]:
    """Semantic candidates and whether the stage ran. Hybrid degrades to lexical only."""
    if embedder is None:
        if mode == "semantic":
            raise SemanticSearchUnavailableError
        return [], False
    t = time.perf_counter()
    try:
        vector = await embedder.embed_query(query)
    except Exception:
        logger.exception("query embedding failed")
        if mode == "semantic":
            raise SemanticSearchUnavailableError from None
        return [], False
    timings["embed_query"] = _ms(t)

    t = time.perf_counter()
    limit = settings.retrieval_semantic_candidates
    ef_search = min(_EF_SEARCH_MAX, max(_EF_SEARCH_MIN, limit * 2))
    await session.execute(sql.SET_SCAN, {"ef_search": str(ef_search)})
    ids = [
        row[0]
        for row in await session.execute(
            sql.SEMANTIC,
            {
                "qvec": vector_literal(vector),
                "workspace_id": workspace_id,
                "model_key": embedder.model_key,
                "page_ids": page_ids,
                "limit": limit,
            },
        )
    ]
    timings["semantic"] = _ms(t)
    return ids, True
