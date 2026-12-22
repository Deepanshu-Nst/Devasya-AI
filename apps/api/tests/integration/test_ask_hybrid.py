"""V0/V1 hybrid answering: general answers without evidence, cited workspace answers with it."""

# ruff: noqa: F811

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest

from devasya_api.ask.prompt import GENERAL_SYSTEM_PROMPT, HYBRID_SYSTEM_PROMPT
from devasya_api.llm.protocols import ChatMessage
from tests.integration.ask_support import AskEnv, ask_env, parse_sse  # noqa: F401
from tests.integration.knowledge_support import fake_reranker, kenv  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def hybrid(ask_env: AskEnv) -> AskEnv:
    settings = ask_env.app.state.settings
    ask_env.app.state.settings = settings.model_copy(update={"ask_answer_mode": "hybrid"})
    return ask_env


def _answer_with(env: AskEnv, text: str) -> None:
    def answer(messages: Sequence[ChatMessage]) -> str:
        return text

    env.llm._answer = answer  # type: ignore[method-assign]


async def test_general_question_without_evidence_gets_a_general_answer(hybrid: AskEnv) -> None:
    hybrid.app.state.reranker = fake_reranker(["xylophone"])
    # A model that wrongly emits a citation marker: it must be stripped, nothing is cited.
    _answer_with(hybrid, "Reinforcement learning learns from rewards [S1].\nConfidence: high")
    r = await hybrid.ask(question="What is reinforcement learning?")
    assert r.status_code == 200, r.text
    msg = r.json()["assistant_message"]
    assert msg["status"] == "completed"
    assert msg["content"] == "Reinforcement learning learns from rewards."
    assert msg["citations"] == []
    meta: dict[str, Any] = msg["metadata"]
    assert meta["answer_mode"] == "general"
    assert meta["insufficient_evidence"] is True
    assert meta["confidence"] == "none"
    assert meta["rejected_citations"] == 1
    assert meta["retrieval"]["evidence"] == 0

    [call] = hybrid.llm.calls
    assert call[0].role == "system"
    assert call[0].content == GENERAL_SYSTEM_PROMPT
    user = call[-1].content
    assert "<evidence" not in user
    assert "reinforcement learning" in user.lower()
    # No workspace text reaches a general prompt.
    assert "Reciprocal rank fusion" not in user


async def test_general_answer_streams(hybrid: AskEnv) -> None:
    hybrid.app.state.reranker = fake_reranker(["xylophone"])
    _answer_with(hybrid, "A quasar is a very bright galactic nucleus.")
    events = parse_sse((await hybrid.ask(question="What is a quasar?", stream=True)).text)
    names = [name for name, _ in events]
    assert "delta" in names
    assert ("status", {"stage": "generating"}) in events
    final = events[-1][1]["message"]
    assert final["metadata"]["answer_mode"] == "general"
    assert final["content"] == "A quasar is a very bright galactic nucleus."


async def test_workspace_question_is_cited_and_marked_workspace(hybrid: AskEnv) -> None:
    r = await hybrid.ask()
    msg = r.json()["assistant_message"]
    assert msg["metadata"]["answer_mode"] == "workspace"
    assert msg["metadata"]["insufficient_evidence"] is False
    assert msg["metadata"]["confidence"] == "high"
    assert [c["ref"] for c in msg["citations"]] == ["S1"]
    [call] = hybrid.llm.calls
    assert call[0].content == HYBRID_SYSTEM_PROMPT
    assert "<evidence " in call[-1].content


async def test_irrelevant_evidence_yields_an_uncited_general_answer(hybrid: AskEnv) -> None:
    hybrid.llm.mode = "lacks"
    msg = (await hybrid.ask()).json()["assistant_message"]
    assert msg["citations"] == []
    assert msg["metadata"]["answer_mode"] == "general"
    assert msg["metadata"]["insufficient_evidence"] is True


async def test_grounded_mode_still_abstains(ask_env: AskEnv) -> None:
    ask_env.app.state.reranker = fake_reranker(["xylophone"])
    msg = (await ask_env.ask(question="What is reinforcement learning?")).json()[
        "assistant_message"
    ]
    assert "does not contain enough information" in msg["content"]
    assert "answer_mode" not in msg["metadata"]
    assert ask_env.llm.calls == []
