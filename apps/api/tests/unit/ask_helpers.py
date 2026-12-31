"""Builders for retrieved blocks used by the ask unit tests."""

from __future__ import annotations

from uuid import uuid4

from devasya_api.retrieval.types import RetrievedBlock


def block(
    text: str,
    *,
    rank: int = 1,
    title: str = "Page",
    heading: tuple[str, ...] = (),
    score: float | None = 1.0,
    source_block_id: str | None = "b1",
) -> RetrievedBlock:
    return RetrievedBlock(
        block_id=uuid4(),
        source_block_id=source_block_id,
        page_id=uuid4(),
        page_title=title,
        heading_path=list(heading),
        block_type="paragraph",
        text=text,
        source_revision=1,
        lexical_rank=rank,
        semantic_rank=None,
        rrf_score=1.0 / rank,
        rerank_score=score,
        rank=rank,
    )
