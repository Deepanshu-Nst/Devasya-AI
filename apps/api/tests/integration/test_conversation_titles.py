"""Automatic conversation titles end to end (real Postgres + RLS, fake LLMs on app.state)."""

# ruff: noqa: F811

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from typing import Any

import pytest
from sqlalchemy import update

from devasya_api.ask import titles
from devasya_api.ask.pipeline import tenant_transaction
from devasya_api.db.models import Conversation
from devasya_api.llm.errors import LLMUnavailableError
from devasya_api.llm.protocols import ChatMessage
from tests.integration.ask_support import QUESTION, AskEnv, ask_env, parse_sse  # noqa: F401
from tests.integration.knowledge_support import kenv  # noqa: F401

pytestmark = pytest.mark.integration

HEURISTIC = "How does reciprocal rank fusion work"


class TitleLLM:
    """Fake title provider; ``hold`` blocks the reply until released."""

    name = "fake-title"

    def __init__(self, reply: str = '"Rank fusion explained."', *, error: bool = False) -> None:
        self.reply = reply
        self.error = error
        self.calls: list[list[ChatMessage]] = []
        self.hold: asyncio.Event | None = None
        self.called = asyncio.Event()

    async def complete(self, messages: Sequence[ChatMessage], *, model: str) -> str:
        self.calls.append(list(messages))
        self.called.set()
        if self.hold is not None:
            await self.hold.wait()
        if self.error:
            raise LLMUnavailableError
        return self.reply

    async def stream(self, messages: Sequence[ChatMessage], *, model: str) -> AsyncIterator[str]:
        yield await self.complete(messages, model=model)


async def _title(env: AskEnv, conversation_id: str) -> str:
    r = await env.api.get(env.owner, f"/workspaces/{env.ws}/conversations/{conversation_id}")
    assert r.status_code == 200, r.text
    title: str = r.json()["conversation"]["title"]
    return title


async def _rename(env: AskEnv, conversation_id: str, title: str) -> None:
    """Stand-in for a user rename (there is no rename endpoint yet), under the user's RLS."""
    async with tenant_transaction(env.app.state.session_factory, env.owner.user_id) as session:
        await session.execute(
            update(Conversation).where(Conversation.id == conversation_id).values(title=title)
        )


async def test_first_answer_gets_a_generated_title_and_later_turns_keep_it(
    ask_env: AskEnv,
) -> None:
    llm = TitleLLM()
    ask_env.app.state.title_llm_provider = llm
    r = await ask_env.ask(stream=True)
    assert r.status_code == 200, r.text
    events = parse_sse(r.text)
    assert events[-1][0] == "done"
    conversation_id = events[0][1]["conversation_id"]

    await titles.wait_for_titles()
    assert await _title(ask_env, conversation_id) == "Rank fusion explained"
    [call] = llm.calls
    assert QUESTION in call[1].content
    assert "Reciprocal rank fusion merges the rankings" in call[1].content
    assert "[S1]" not in call[1].content
    # The answer prompt never saw the title request.
    assert all("You name chat conversations" not in m.content for c in ask_env.llm.calls for m in c)
    listed = await ask_env.conversations(ask_env.owner)
    assert listed[0]["title"] == "Rank fusion explained"

    # A second turn does not title again.
    llm.reply = "Something else"
    r = await ask_env.ask(conversation_id=conversation_id)
    assert r.status_code == 200, r.text
    await titles.wait_for_titles()
    assert len(llm.calls) == 1
    assert await _title(ask_env, conversation_id) == "Rank fusion explained"


async def test_rename_before_the_title_arrives_is_kept(ask_env: AskEnv) -> None:
    llm = TitleLLM()
    llm.hold = asyncio.Event()
    ask_env.app.state.title_llm_provider = llm
    r = await ask_env.ask()  # JSON: the response does not wait for the title
    assert r.status_code == 200, r.text
    conversation_id = r.json()["conversation_id"]
    assert await _title(ask_env, conversation_id) == HEURISTIC

    await asyncio.wait_for(llm.called.wait(), 5)
    await _rename(ask_env, conversation_id, "My fusion notes")
    llm.hold.set()
    await titles.wait_for_titles()
    assert await _title(ask_env, conversation_id) == "My fusion notes"


async def test_user_chosen_title_is_never_replaced(ask_env: AskEnv) -> None:
    llm = TitleLLM()
    ask_env.app.state.title_llm_provider = llm
    created = await ask_env.api.post(
        ask_env.owner, f"/workspaces/{ask_env.ws}/conversations", {"title": "Roadmap"}
    )
    assert created.status_code == 201, created.text
    conversation_id = created.json()["id"]
    r = await ask_env.ask(conversation_id=conversation_id)
    assert r.status_code == 200, r.text
    await titles.wait_for_titles()
    assert llm.calls == []  # not even asked
    assert await _title(ask_env, conversation_id) == "Roadmap"


async def test_provider_failure_keeps_the_heuristic_title(ask_env: AskEnv) -> None:
    ask_env.app.state.title_llm_provider = TitleLLM(error=True)
    r = await ask_env.ask(question="hi", stream=True)
    assert r.status_code == 200, r.text
    events = parse_sse(r.text)
    assert events[-1][0] == "done"
    await titles.wait_for_titles()
    assert await _title(ask_env, events[0][1]["conversation_id"]) == "Quick hello"


async def test_setting_off_uses_the_heuristic_only(ask_env: AskEnv) -> None:
    llm = TitleLLM()
    ask_env.app.state.title_llm_provider = llm
    settings: Any = ask_env.app.state.settings
    ask_env.app.state.settings = settings.model_copy(update={"conversation_titles_llm": False})
    r = await ask_env.ask(question="What is the deadline for the project submission next week?")
    assert r.status_code == 200, r.text
    await titles.wait_for_titles()
    assert llm.calls == []
    assert await _title(ask_env, r.json()["conversation_id"]) == "What is the deadline"
