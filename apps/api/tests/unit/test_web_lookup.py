from __future__ import annotations

import pytest

from devasya_api.web.lookup import is_lookup_question


@pytest.mark.parametrize(
    "question",
    [
        "What is Damru Fest at Rishihood University ?",
        "do you know about quantica esports fest",
        "Who is the CEO of Groq?",
        "latest news on the Indian budget",
        "When is the next F1 race?",
    ],
)
def test_lookups(question: str) -> None:
    assert is_lookup_question(question)


@pytest.mark.parametrize(
    "question",
    [
        "Write a poem about rain",
        "How should I prioritise my to-do list?",
        "What is the difference between TCP and UDP?",
        "hi",
        "Fix this Python function for me",
    ],
)
def test_not_lookups(question: str) -> None:
    assert not is_lookup_question(question)


def test_evidence_must_mention_the_subject() -> None:
    from devasya_api.web.lookup import evidence_covers

    q = "What is Damru Fest at Rishihood University ?"
    assert not evidence_covers(q, ["Quantica esports fest at Rishihood University, 20th & 21st"])
    assert evidence_covers(q, ["Damru Fest is the cultural fest of Rishihood"])
    assert evidence_covers("hi", [])
