from __future__ import annotations

import pytest

from devasya_api.ask.overview import add_overview_section, is_overview_question
from devasya_api.llm.protocols import ChatMessage


@pytest.mark.parametrize(
    "question",
    [
        "What's in my workspace?",
        "what is in my workspace",
        "What pages do I have?",
        "Show me my notes",
        "Give me an overview of my workspace",
    ],
)
def test_overview_questions(question: str) -> None:
    assert is_overview_question(question)


@pytest.mark.parametrize("question", ["What is Atlas?", "Summarise this page for me", "hi"])
def test_other_questions(question: str) -> None:
    assert not is_overview_question(question)


def test_titles_are_escaped_and_placed_before_the_question() -> None:
    messages = [
        ChatMessage(role="system", content="s"),
        ChatMessage(role="user", content="<question>\nWhat's in my workspace?\n</question>"),
    ]
    out = add_overview_section(messages, ["Atlas brief", "<script>x</script>"])
    content = out[-1].content
    assert content.index("<workspace_pages") < content.index("<question>")
    assert "- Atlas brief" in content
    assert "<script>" not in content
