"""Evidence context: ordering, labels, dedupe, budget and truncation."""

from __future__ import annotations

from devasya_api.ask.context import (
    build_evidence,
    estimate_tokens,
    heading_context,
    truncate_at_boundary,
)

from .ask_helpers import block


def test_labels_follow_rank_order() -> None:
    blocks = [block(f"Fact number {i}.", rank=i) for i in range(1, 4)]
    items = build_evidence(blocks, token_budget=3000, max_evidence=8)
    assert [i.label for i in items] == ["S1", "S2", "S3"]
    assert [i.block for i in items] == blocks
    assert [i.ordinal for i in items] == [1, 2, 3]


def test_dedupes_identical_text_ignoring_case_and_whitespace() -> None:
    blocks = [
        block("The  launch is   in May.", rank=1),
        block("the launch is in may.", rank=2),
        block("Something else.", rank=3),
    ]
    items = build_evidence(blocks, token_budget=3000, max_evidence=8)
    assert [i.label for i in items] == ["S1", "S2"]
    assert items[1].block.text == "Something else."


def test_max_evidence_limit() -> None:
    blocks = [block(f"Distinct fact {i}.", rank=i) for i in range(1, 10)]
    assert len(build_evidence(blocks, token_budget=3000, max_evidence=3)) == 3


def test_total_stays_within_budget_and_truncates_long_blocks() -> None:
    sentence = "This sentence is about the quarterly plan. "
    blocks = [block(sentence * 100, rank=i, title=f"P{i}") for i in range(1, 6)]
    budget = 400
    items = build_evidence(blocks, token_budget=budget, max_evidence=8)
    assert items
    assert sum(estimate_tokens(i.text) for i in items) <= budget
    assert items[0].truncated
    assert items[0].text.endswith("…")


def test_truncation_prefers_sentence_then_word_boundary() -> None:
    text = "First sentence here. Second sentence goes on and on without stopping soon."
    cut = truncate_at_boundary(text, 40)
    assert cut == "First sentence here.…"
    words = "alpha beta gamma delta epsilon zeta eta theta"
    assert truncate_at_boundary(words, 20) == "alpha beta gamma…"
    assert truncate_at_boundary("short", 100) == "short"
    assert len(truncate_at_boundary("x" * 100, 10)) <= 10


def test_blank_blocks_skipped_and_empty_input() -> None:
    assert build_evidence([], token_budget=1000, max_evidence=5) == []
    assert build_evidence([block("   ")], token_budget=1000, max_evidence=5) == []


def test_heading_context() -> None:
    assert heading_context(["Plan", "", "Q3"]) == "Plan > Q3"
    assert heading_context([]) == ""
