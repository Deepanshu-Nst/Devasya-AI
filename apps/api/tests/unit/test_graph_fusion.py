"""Graph + hybrid fusion (RRF then reranker), traversal scoring and entity-link rules."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import uuid4

from devasya_api.graph.retrieval import accept_link, path_score, question_grams
from devasya_api.knowledge.providers import AsyncReranker
from devasya_api.retrieval.graph_fusion import (
    GraphCandidate,
    fuse_and_rerank,
    fuse_rankings,
    hybrid_explanations,
)
from devasya_api.retrieval.types import RetrievalResult, RetrievedBlock


def _block(
    text: str, *, rank: int = 1, lexical: int | None = None, rerank: float | None = None
) -> RetrievedBlock:
    return RetrievedBlock(
        block_id=uuid4(),
        source_block_id=text[:8],
        page_id=uuid4(),
        page_title="Page",
        heading_path=[],
        block_type="paragraph",
        text=text,
        source_revision=1,
        lexical_rank=lexical,
        semantic_rank=None,
        rrf_score=1 / (60 + rank),
        rerank_score=rerank,
        rank=rank,
    )


def _result(blocks: list[RetrievedBlock], reranked: bool = False) -> RetrievalResult:
    return RetrievalResult(
        results=blocks,
        lexical_candidates=len(blocks),
        semantic_candidates=0,
        fused_candidates=len(blocks),
        reranked=reranked,
        semantic_available=False,
    )


class KeywordReranker:
    model_key = "keyword@1"

    def __init__(self, word: str) -> None:
        self.word = word
        self.passages: list[str] = []

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        self.passages.extend(passages)
        return [5.0 if self.word in p else 0.0 for p in passages]


def test_rrf_rewards_blocks_found_by_both_channels() -> None:
    a, b, c = _block("a", rank=1), _block("b", rank=2), _block("c", rank=3)
    fused = fuse_rankings(
        [a, b], [GraphCandidate(c, "x", "inferred"), GraphCandidate(b, "y", None)]
    )
    assert next(i.block_id for i in fused) == b.block_id
    assert fused[0].ranks == {"hybrid": 2, "graph": 2}


async def test_graph_only_blocks_are_reranked_and_explained() -> None:
    hybrid = [
        _block("plain one", rank=1, lexical=1, rerank=1.0),
        _block("plain two", rank=2, lexical=2, rerank=0.5),
    ]
    graph_block = _block("the nordcell decision", rank=1)
    reranker = KeywordReranker("nordcell")
    result, explanations = await fuse_and_rerank(
        "q",
        _result(hybrid, reranked=True),
        [GraphCandidate(graph_block, "Nordcell -SUPERSEDES-> VoltCore", "inferred")],
        reranker=AsyncReranker(reranker),
        top_k=3,
    )
    assert reranker.passages == ["Page\nthe nordcell decision"]  # only the unscored block
    assert next(b.block_id for b in result.results) == graph_block.block_id
    assert [b.rank for b in result.results] == [1, 2, 3]
    top = explanations[0]
    assert top.channels == ("graph",)
    assert top.graph_rank == 1
    assert top.hybrid_rank is None
    assert top.graph_path == "Nordcell -SUPERSEDES-> VoltCore"
    assert top.graph_fact_status == "inferred"
    assert top.rerank_score == 5.0
    assert explanations[1].channels == ("lexical",)
    assert result.reranked


async def test_without_reranker_fused_order_is_kept() -> None:
    hybrid = [_block("one", rank=1, lexical=1), _block("two", rank=2, lexical=2)]
    graph_block = _block("three")
    result, explanations = await fuse_and_rerank(
        "q", _result(hybrid), [GraphCandidate(graph_block, "p", None)], reranker=None, top_k=2
    )
    # Both rank-1 items tie on RRF (1/61; ties break by id); the hybrid rank-2 item drops out.
    assert {b.block_id for b in result.results} == {hybrid[0].block_id, graph_block.block_id}
    assert [e.rank for e in explanations] == [1, 2]
    assert all(b.rerank_score is None for b in result.results)


def test_hybrid_explanations_report_channels() -> None:
    block = _block("x", lexical=3)
    [exp] = hybrid_explanations(_result([block]))
    assert exp.channels == ("lexical",)
    assert exp.lexical_rank == 3
    assert exp.graph_rank is None
    assert exp.as_dict()["block_id"] == str(block.block_id)


def test_path_score_decays_with_depth_and_confidence() -> None:
    one = path_score(1.0, 0.8)
    two = path_score(one, 0.8)
    assert 0 < two < one < 1.0
    assert path_score(1.0, 0.0) > 0  # a floor keeps zero-confidence edges explorable


def test_entity_linking_rules() -> None:
    q = "who drafts the nordcell supply contract"
    assert accept_link("nordcell", q, 0.7, False) == 0.9
    assert accept_link("nordcell", q, 0.2, True) == 1.0
    assert accept_link("volt core", q, 0.65, False) == 0.0
    long_name = "switch the battery cell supplier from voltcore to nordcell effective"
    assert accept_link(long_name, q, 0.62, False) == 0.0
    assert accept_link("the", q, 0.9, False) == 0.0


def test_question_grams_skip_stop_words() -> None:
    grams = question_grams("Who owns the Atlas Lite warranty?")
    assert "atlas lite" in grams
    assert "atlas" in grams
    assert "the" not in grams
    assert "who owns" not in grams
    assert all(isinstance(g, str) for g in grams)
