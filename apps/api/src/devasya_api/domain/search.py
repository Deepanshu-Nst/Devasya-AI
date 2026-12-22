"""Search request and response schemas (contract section 6)."""

from __future__ import annotations

from typing import Literal
from urllib.parse import quote
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from devasya_api.retrieval.types import RetrievalResult, RetrievedBlock

EXCERPT_MAX_CHARS = 300


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=10, ge=1, le=50)
    page_ids: list[UUID] | None = Field(default=None, max_length=50)
    mode: Literal["hybrid", "lexical", "semantic"] = "hybrid"
    rerank: bool = True

    @field_validator("query")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query must not be blank")
        return value


class SearchScores(BaseModel):
    lexical_rank: int | None
    semantic_rank: int | None
    rrf: float
    rerank: float | None


class SearchCitation(BaseModel):
    page_id: UUID
    block_id: UUID
    source_block_id: str | None
    route: str


class SearchHit(BaseModel):
    rank: int
    block_id: UUID
    source_block_id: str | None
    page_id: UUID
    page_title: str
    heading_path: list[str]
    block_type: str
    excerpt: str
    source_revision: int
    scores: SearchScores
    citation: SearchCitation


class SearchDiagnostics(BaseModel):
    lexical_candidates: int
    semantic_candidates: int
    fused_candidates: int
    reranked: bool
    semantic_available: bool
    timings_ms: dict[str, float]


class SearchResponse(BaseModel):
    results: list[SearchHit]
    diagnostics: SearchDiagnostics


def excerpt_of(text: str) -> str:
    """At most 300 characters; an ellipsis marks truncation (and counts toward the limit)."""
    if len(text) <= EXCERPT_MAX_CHARS:
        return text
    return text[: EXCERPT_MAX_CHARS - 1].rstrip() + "…"


def citation_route(workspace_id: UUID, page_id: UUID, source_block_id: str | None) -> str:
    """``/pages/{page_id}?workspace={workspace_id}&block={source_block_id}`` (block optional)."""
    route = f"/pages/{page_id}?workspace={workspace_id}"
    if source_block_id:
        route += f"&block={quote(source_block_id, safe='')}"
    return route


def _hit(workspace_id: UUID, block: RetrievedBlock) -> SearchHit:
    return SearchHit(
        rank=block.rank,
        block_id=block.block_id,
        source_block_id=block.source_block_id,
        page_id=block.page_id,
        page_title=block.page_title,
        heading_path=block.heading_path,
        block_type=block.block_type,
        excerpt=excerpt_of(block.text),
        source_revision=block.source_revision,
        scores=SearchScores(
            lexical_rank=block.lexical_rank,
            semantic_rank=block.semantic_rank,
            rrf=block.rrf_score,
            rerank=block.rerank_score,
        ),
        citation=SearchCitation(
            page_id=block.page_id,
            block_id=block.block_id,
            source_block_id=block.source_block_id,
            route=citation_route(workspace_id, block.page_id, block.source_block_id),
        ),
    )


def to_response(workspace_id: UUID, result: RetrievalResult) -> SearchResponse:
    return SearchResponse(
        results=[_hit(workspace_id, block) for block in result.results],
        diagnostics=SearchDiagnostics(
            lexical_candidates=result.lexical_candidates,
            semantic_candidates=result.semantic_candidates,
            fused_candidates=result.fused_candidates,
            reranked=result.reranked,
            semantic_available=result.semantic_available,
            timings_ms=result.timings_ms,
        ),
    )
