"""Reciprocal Rank Fusion: pure function behaviour."""

from __future__ import annotations

from uuid import UUID

import pytest

from devasya_api.retrieval.rrf import reciprocal_rank_fusion


def uid(n: int) -> UUID:
    return UUID(int=n)


def test_score_is_sum_of_reciprocal_ranks() -> None:
    fused = reciprocal_rank_fusion(
        {"lexical": [uid(1), uid(2)], "semantic": [uid(2), uid(1)]}, k=60
    )
    by_id = {item.block_id: item for item in fused}
    assert by_id[uid(1)].score == pytest.approx(1 / 61 + 1 / 62)
    assert by_id[uid(2)].score == pytest.approx(1 / 62 + 1 / 61)
    assert by_id[uid(1)].ranks == {"lexical": 1, "semantic": 2}


def test_ties_are_broken_by_block_id() -> None:
    fused = reciprocal_rank_fusion({"lexical": [uid(9)], "semantic": [uid(3)]}, k=60)
    assert [item.block_id for item in fused] == [uid(3), uid(9)]
    assert fused[0].score == fused[1].score


def test_output_does_not_depend_on_ranker_order() -> None:
    a = reciprocal_rank_fusion({"lexical": [uid(1), uid(2)], "semantic": [uid(3), uid(1)]})
    b = reciprocal_rank_fusion({"semantic": [uid(3), uid(1)], "lexical": [uid(1), uid(2)]})
    assert a == b


def test_duplicates_within_a_list_keep_best_position() -> None:
    fused = reciprocal_rank_fusion({"lexical": [uid(1), uid(2), uid(1), uid(3)]}, k=10)
    assert [item.block_id for item in fused] == [uid(1), uid(2), uid(3)]
    assert fused[2].ranks == {"lexical": 3}  # duplicates do not consume a rank


def test_missing_ranks_contribute_nothing() -> None:
    fused = reciprocal_rank_fusion({"lexical": [uid(1)], "semantic": []}, k=60)
    assert len(fused) == 1
    assert fused[0].ranks == {"lexical": 1}
    assert fused[0].score == pytest.approx(1 / 61)


def test_item_in_both_lists_outranks_single_list_item() -> None:
    fused = reciprocal_rank_fusion({"lexical": [uid(5), uid(1)], "semantic": [uid(2), uid(1)]})
    assert fused[0].block_id == uid(1)


def test_k_changes_the_scale() -> None:
    small = reciprocal_rank_fusion({"a": [uid(1)]}, k=1)[0].score
    large = reciprocal_rank_fusion({"a": [uid(1)]}, k=1000)[0].score
    assert small == pytest.approx(0.5)
    assert large == pytest.approx(1 / 1001)


def test_invalid_k_and_empty_input() -> None:
    with pytest.raises(ValueError, match="k must"):
        reciprocal_rank_fusion({"a": [uid(1)]}, k=0)
    assert reciprocal_rank_fusion({}) == []
