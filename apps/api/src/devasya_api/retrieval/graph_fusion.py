"""Fuse hybrid retrieval with GraphRAG evidence: RRF, then the existing reranker.

``fuse_rankings`` (pure) applies Reciprocal Rank Fusion to two ranked lists: the hybrid
result (lexical + semantic, already fused and reranked by the M3 service) and the graph
evidence blocks (ranked by path score). ``fuse_and_rerank`` keeps the best fused
candidates, scores the ones without a Cross-Encoder score (graph-only blocks) with the same
reranker, and orders by rerank score (fused score when no reranker is configured). Every
result carries a :class:`SourceExplanation` (which channel found it, at which rank, the graph
path, the rerank score) so the UI can show "why this source".
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal
from uuid import UUID

from devasya_api.knowledge.providers import AsyncReranker
from devasya_api.retrieval.rrf import FusedItem, reciprocal_rank_fusion
from devasya_api.retrieval.service import rerank_passage
from devasya_api.retrieval.types import RetrievalResult, RetrievedBlock

logger = logging.getLogger("devasya_api.retrieval.graph_fusion")


@dataclass(frozen=True, slots=True)
class GraphCandidate:
    """One graph evidence block with the path that led to it."""

    block: RetrievedBlock
    via: str
    fact_status: str | None


@dataclass(frozen=True, slots=True)
class SourceExplanation:
    block_id: UUID
    channels: tuple[str, ...]
    lexical_rank: int | None
    semantic_rank: int | None
    hybrid_rank: int | None
    graph_rank: int | None
    graph_path: str | None
    graph_fact_status: str | None
    fused_score: float
    rerank_score: float | None
    rank: int

    def as_dict(self) -> dict[str, object]:
        return {
            "block_id": str(self.block_id),
            "channels": list(self.channels),
            "lexical_rank": self.lexical_rank,
            "semantic_rank": self.semantic_rank,
            "hybrid_rank": self.hybrid_rank,
            "graph_rank": self.graph_rank,
            "graph_path": self.graph_path,
            "graph_fact_status": self.graph_fact_status,
            "fused_score": round(self.fused_score, 6),
            "rerank_score": None if self.rerank_score is None else round(self.rerank_score, 4),
            "rank": self.rank,
        }


def fuse_rankings(
    hybrid: Sequence[RetrievedBlock], graph: Sequence[GraphCandidate], *, k: int = 60
) -> list[FusedItem]:
    return reciprocal_rank_fusion(
        {"hybrid": [b.block_id for b in hybrid], "graph": [c.block.block_id for c in graph]}, k=k
    )


def explain(
    block: RetrievedBlock,
    item: FusedItem,
    graph_by_id: dict[UUID, GraphCandidate],
    hybrid_by_id: dict[UUID, RetrievedBlock],
    rank: int,
) -> SourceExplanation:
    hybrid = hybrid_by_id.get(block.block_id)
    channels: list[str] = []
    if hybrid is not None and hybrid.lexical_rank is not None:
        channels.append("lexical")
    if hybrid is not None and hybrid.semantic_rank is not None:
        channels.append("semantic")
    if hybrid is not None and not channels:
        channels.append("hybrid")
    candidate = graph_by_id.get(block.block_id)
    if candidate is not None:
        channels.append("graph")
    return SourceExplanation(
        block_id=block.block_id,
        channels=tuple(channels),
        lexical_rank=hybrid.lexical_rank if hybrid else None,
        semantic_rank=hybrid.semantic_rank if hybrid else None,
        hybrid_rank=item.ranks.get("hybrid"),
        graph_rank=item.ranks.get("graph"),
        graph_path=candidate.via if candidate else None,
        graph_fact_status=candidate.fact_status if candidate else None,
        fused_score=item.score,
        rerank_score=block.rerank_score,
        rank=rank,
    )


async def fuse_and_rerank(
    query: str,
    hybrid: RetrievalResult,
    graph: Sequence[GraphCandidate],
    *,
    reranker: AsyncReranker | None,
    top_k: int,
    rrf_k: int = 60,
    candidates: int = 30,
    final: Literal["rerank", "rrf"] = "rerank",
) -> tuple[RetrievalResult, list[SourceExplanation]]:
    """Fused, reranked top ``top_k`` plus one explanation per returned block.

    ``final="rerank"``: the Cross-Encoder score orders the fused candidates (the reranker is
    the final judge). ``final="rrf"``: the reranked order and the graph order are fused once
    more with RRF, so a block reached through a relationship keeps credit even when its text
    does not match the question (multi-hop). See graphrag.md for the measured difference."""
    hybrid_by_id = {b.block_id: b for b in hybrid.results}
    graph_by_id: dict[UUID, GraphCandidate] = {}
    for c in graph:
        graph_by_id.setdefault(c.block.block_id, c)
    fused = fuse_rankings(hybrid.results, list(graph_by_id.values()), k=rrf_k)
    take = fused[: max(top_k, candidates)]
    blocks: dict[UUID, RetrievedBlock] = {}
    for item in take:
        block = hybrid_by_id.get(item.block_id)
        if block is None:
            block = graph_by_id[item.block_id].block
        blocks[item.block_id] = block
    scores: dict[UUID, float] = {
        bid: b.rerank_score for bid, b in blocks.items() if b.rerank_score is not None
    }
    reranked = hybrid.reranked
    if reranker is not None:
        missing = [bid for bid in blocks if bid not in scores]
        if missing:
            try:
                values = await reranker.score(
                    query,
                    [
                        rerank_passage(
                            blocks[b].page_title, " / ".join(blocks[b].heading_path), blocks[b].text
                        )
                        for b in missing
                    ],
                )
                scores.update(zip(missing, values, strict=True))
                reranked = True
            except Exception:
                logger.exception("graph rerank failed; keeping fused order")
    by_item = {item.block_id: item for item in take}
    if reranker is not None and all(bid in scores for bid in blocks):
        order = sorted(take, key=lambda i: (-scores[i.block_id], -i.score, i.block_id.int))
        if final == "rrf":
            graph_order = [
                c.block.block_id for c in graph_by_id.values() if c.block.block_id in blocks
            ]
            refused = reciprocal_rank_fusion(
                {"rerank": [i.block_id for i in order], "graph": graph_order}, k=rrf_k
            )
            by_item = {
                item.block_id: FusedItem(item.block_id, item.score, by_item[item.block_id].ranks)
                for item in refused
            }
            order = [by_item[item.block_id] for item in refused]
    else:
        order = list(take)
    results: list[RetrievedBlock] = []
    explanations: list[SourceExplanation] = []
    for position, item in enumerate(order[:top_k], start=1):
        block = replace(
            blocks[item.block_id],
            rrf_score=item.score,
            rerank_score=scores.get(item.block_id),
            rank=position,
        )
        results.append(block)
        explanations.append(
            explain(block, by_item[item.block_id], graph_by_id, hybrid_by_id, position)
        )
    timings = dict(hybrid.timings_ms)
    return (
        RetrievalResult(
            results=results,
            lexical_candidates=hybrid.lexical_candidates,
            semantic_candidates=hybrid.semantic_candidates,
            fused_candidates=hybrid.fused_candidates
            + sum(1 for b in graph_by_id if b not in hybrid_by_id),
            reranked=reranked,
            semantic_available=hybrid.semantic_available,
            timings_ms=timings,
        ),
        explanations,
    )


def hybrid_explanations(result: RetrievalResult) -> list[SourceExplanation]:
    """Explanations for a plain hybrid result (graph not used or found nothing)."""
    out = []
    for block in result.results:
        channels = tuple(
            name
            for name, value in (("lexical", block.lexical_rank), ("semantic", block.semantic_rank))
            if value is not None
        )
        out.append(
            SourceExplanation(
                block_id=block.block_id,
                channels=channels or ("hybrid",),
                lexical_rank=block.lexical_rank,
                semantic_rank=block.semantic_rank,
                hybrid_rank=block.rank,
                graph_rank=None,
                graph_path=None,
                graph_fact_status=None,
                fused_score=block.rrf_score,
                rerank_score=block.rerank_score,
                rank=block.rank,
            )
        )
    return out
