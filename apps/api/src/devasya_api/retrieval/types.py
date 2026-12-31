"""Retrieval result types (contract section 6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID


@dataclass(frozen=True, slots=True)
class RetrievedBlock:
    block_id: UUID
    source_block_id: str | None
    page_id: UUID
    page_title: str
    heading_path: list[str]
    block_type: str
    text: str
    source_revision: int
    lexical_rank: int | None
    semantic_rank: int | None
    rrf_score: float
    rerank_score: float | None
    rank: int


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    results: list[RetrievedBlock]
    lexical_candidates: int
    semantic_candidates: int
    fused_candidates: int
    reranked: bool
    semantic_available: bool
    timings_ms: dict[str, float] = field(default_factory=dict)
