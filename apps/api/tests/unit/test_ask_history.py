"""Follow-up questions: history selection, retrieval query rule, message layout."""

from __future__ import annotations

from devasya_api.ask.citations import strip_citations
from devasya_api.ask.history import (
    Turn,
    history_messages,
    is_context_dependent,
    retrieval_query,
    select_turns,
)
from devasya_api.ask.prompt import SYSTEM_PROMPT, build_messages

from .ask_helpers import block


def test_strip_citations_removes_all_markers() -> None:
    assert strip_citations("Launch is in May [S1][S2]. Budget fixed [S3, S4].") == (
        "Launch is in May. Budget fixed."
    )


def test_context_dependence_rule() -> None:
    assert is_context_dependent("and the budget?")  # short
    assert is_context_dependent("What about the new office in Berlin for next year then")
    assert is_context_dependent("Who approved it during the last planning meeting held in May")
    assert not is_context_dependent("When is the quarterly budget review scheduled to happen")


def test_retrieval_query_combines_previous_and_current_deterministically() -> None:
    previous = "When is the quarterly budget review?"
    assert retrieval_query("who attends it?", previous) == f"{previous} who attends it?"
    # A self-contained question is not touched, nor is a first question.
    long_q = "When is the quarterly budget review scheduled to happen in March"
    assert retrieval_query(long_q, previous) == long_q
    assert retrieval_query("who attends it?", None) == "who attends it?"


def test_retrieval_query_keeps_current_question_whole_and_bounded() -> None:
    previous = "word " * 300
    out = retrieval_query("and then?", previous)
    assert out.endswith("and then?")
    assert len(out) <= 500


def test_select_turns_newest_first_within_budget() -> None:
    turns = [Turn(f"question {i}?", "answer text. " * 40) for i in range(5)]
    chosen = select_turns(turns, max_turns=3, token_budget=10_000)
    assert [t.question for t in chosen] == ["question 2?", "question 3?", "question 4?"]
    tight = select_turns(turns, max_turns=3, token_budget=200)
    assert tight
    assert tight[-1].question == "question 4?"  # the newest survives, older ones are dropped
    assert sum(len(t.question) + len(t.answer) for t in tight) <= 200 * 4 + 40
    assert select_turns(turns, max_turns=0, token_budget=1000) == []


def test_select_turns_strips_citations() -> None:
    [turn] = select_turns([Turn("q?", "It is May [S1].")], max_turns=3, token_budget=500)
    assert turn.answer == "It is May."


def test_history_sits_between_system_and_final_user_message() -> None:
    history = history_messages([Turn("first?", "alpha-answer"), Turn("second?", "beta-answer")])
    messages = build_messages("third?", [], history)
    assert [m.role for m in messages] == [
        "system",
        "user",
        "assistant",
        "user",
        "assistant",
        "user",
    ]
    assert messages[0].content == SYSTEM_PROMPT
    assert messages[1].content == "first?"
    assert "third?" in messages[-1].content
    assert "first?" not in messages[0].content
    assert "alpha-answer" not in messages[0].content
    # History never carries evidence markup.
    assert all("<evidence" not in m.content for m in messages[1:-1])


def test_evidence_stays_in_final_message_only() -> None:
    from devasya_api.ask.context import build_evidence

    items = build_evidence([block("Fact text.")], token_budget=1000, max_evidence=3)
    messages = build_messages("q?", items, history_messages([Turn("old?", "older")]))
    assert "<evidence" in messages[-1].content
    assert all("<evidence" not in m.content for m in messages[:-1])
