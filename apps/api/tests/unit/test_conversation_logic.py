"""Question validation, conversation titles and the abstention rule."""

from __future__ import annotations

import pytest

from devasya_api.ask.history import retrieval_query
from devasya_api.ask.pipeline import usable_blocks
from devasya_api.ask.validation import validate_question
from devasya_api.core.errors import AppError
from devasya_api.domain.ask import ConversationCreate
from devasya_api.retrieval.types import RetrievalResult
from devasya_api.services.conversation_titles import title_from_question

from .ask_helpers import block


def test_question_is_trimmed() -> None:
    assert validate_question("  What is the plan?\n", 100) == "What is the plan?"


@pytest.mark.parametrize("bad", ["", "   \n\t ", "a\x00b", "bell\x07", "x" * 101])
def test_invalid_questions_are_422(bad: str) -> None:
    with pytest.raises(AppError) as info:
        validate_question(bad, 100)
    assert info.value.status_code == 422
    assert info.value.code == "validation_error"


def test_tabs_and_newlines_are_allowed() -> None:
    assert validate_question("line one\nline\ttwo", 100) == "line one\nline\ttwo"


def test_title_from_question() -> None:
    assert title_from_question("  hello\n  world ") == "hello world"
    assert len(title_from_question("x" * 500)) == 200


def test_conversation_title_is_trimmed_and_bounded() -> None:
    assert ConversationCreate(title="  Q3  ").title == "Q3"
    assert ConversationCreate().title == ""
    with pytest.raises(ValueError, match="at most 200"):
        ConversationCreate(title="x" * 201)


def test_retrieval_query_is_normalised_and_bounded() -> None:
    assert retrieval_query("a \n b") == "a b"
    assert len(retrieval_query("word " * 400)) == 500


def _result(*scores: float | None) -> RetrievalResult:
    blocks = [block(f"t{i}", rank=i + 1, score=s) for i, s in enumerate(scores)]
    return RetrievalResult(blocks, 5, 5, 5, True, True)


def test_abstention_rule_filters_low_scores() -> None:
    assert usable_blocks(_result(-9.0, -5.0), -4.0) == []
    kept = usable_blocks(_result(2.0, -9.0, -4.0), -4.0)
    assert [b.text for b in kept] == ["t0", "t2"]
    assert len(usable_blocks(_result(None, None), -4.0)) == 2  # reranker disabled
