"""Stage progress, conversation history, crash recovery and token usage for Ask."""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from devasya_api.retrieval import retrieve
from tests.integration.ask_support import QUESTION, AskEnv, ask_env, parse_sse  # noqa: F401
from tests.integration.knowledge_support import fake_reranker, kenv  # noqa: F401

pytestmark = pytest.mark.integration

MARKER = "Quokka-7731"


# ------------------------------------------------------------------ stage progress
async def test_retrieve_reports_stages_in_order(ask_env: AskEnv, as_user: Any) -> None:
    corpus = ask_env.corpus.a
    calls: list[str] = []

    async def on_stage(stage: str) -> None:
        calls.append(stage)

    async def run(reranker: Any, callback: Any) -> None:
        async with as_user(corpus.owner.user_id) as session:
            await retrieve(
                session,
                user_id=corpus.owner.user_id,
                workspace_id=corpus.workspace_id,
                query=QUESTION,
                top_k=5,
                embedder=ask_env.kenv.embedder,
                reranker=reranker,
                settings=ask_env.kenv.settings,
                on_stage=callback,
            )

    await run(fake_reranker(["reciprocal"]), on_stage)
    assert calls == ["retrieving", "reranking"]

    calls.clear()
    await run(None, on_stage)  # reranker disabled: the stage never starts
    assert calls == ["retrieving"]

    calls.clear()
    await run(fake_reranker(["reciprocal"]), lambda stage: calls.append(stage))  # sync callback
    assert calls == ["retrieving", "reranking"]

    async def broken(stage: str) -> None:
        raise RuntimeError("callback bug")

    await run(fake_reranker(["reciprocal"]), broken)  # never fails the retrieval


async def test_sse_status_events_follow_real_stages(ask_env: AskEnv) -> None:
    events = parse_sse((await ask_env.ask(stream=True)).text)
    assert [d["stage"] for n, d in events if n == "status"] == [
        "retrieving",
        "reranking",
        "generating",
    ]
    names = [n for n, _ in events]
    assert names.index("status") < names.index("retrieval")  # reranking came before 'retrieval'
    ask_env.app.state.reranker = None
    events = parse_sse((await ask_env.ask(stream=True)).text)
    assert [d["stage"] for n, d in events if n == "status"] == ["retrieving", "generating"]


# ------------------------------------------------------------------ history
class QuerySpy:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def __call__(self, session: Any, **kwargs: Any) -> Any:
        self.queries.append(kwargs["query"])
        return await retrieve(session, **kwargs)


async def test_follow_up_sends_history_and_combined_retrieval_query(ask_env: AskEnv) -> None:
    spy = QuerySpy()
    ask_env.app.state.ask_retriever = spy
    first = (await ask_env.ask(question=f"{MARKER} how does reciprocal rank fusion work?")).json()
    r = await ask_env.ask(question="and who wrote it?", conversation_id=first["conversation_id"])
    assert r.status_code == 200
    second_call = ask_env.llm.calls[1]
    assert [m.role for m in second_call] == ["system", "user", "assistant", "user"]
    assert MARKER in second_call[1].content
    assert second_call[2].content == "Reciprocal rank fusion merges the rankings."  # no [S1]
    assert "<evidence" not in second_call[1].content + second_call[2].content
    assert MARKER not in second_call[0].content
    assert "and who wrote it?" in second_call[3].content
    assert spy.queries[0].startswith(MARKER)
    assert spy.queries[1] == f"{MARKER} how does reciprocal rank fusion work? and who wrote it?"


async def test_history_never_crosses_conversations_or_users(ask_env: AskEnv) -> None:
    mine = (await ask_env.ask(question=f"{MARKER} how does reciprocal rank fusion work?")).json()
    # New conversation of the same user: no history.
    assert (await ask_env.ask(question="How does reciprocal rank fusion work?")).status_code == 200
    assert [m.role for m in ask_env.llm.calls[1]] == ["system", "user"]
    # Other user, own conversation in their workspace: no history, and no marker anywhere.
    bob, ws_b = ask_env.corpus.b.owner, ask_env.corpus.b.workspace_id
    assert (
        await ask_env.ask(bob, "What about the zebra budget?", workspace_id=ws_b)
    ).status_code == 200
    assert [m.role for m in ask_env.llm.calls[2]] == ["system", "user"]
    assert MARKER not in "".join(m.content for m in ask_env.llm.calls[1] + ask_env.llm.calls[2])
    # Bob cannot continue Alice's conversation: 404 and nothing reaches the model.
    before = len(ask_env.llm.calls)
    r = await ask_env.ask(
        bob, "continue?", workspace_id=ws_b, conversation_id=mine["conversation_id"]
    )
    assert r.status_code == 404
    assert len(ask_env.llm.calls) == before


async def test_failed_turns_are_not_history(ask_env: AskEnv) -> None:
    ask_env.llm.mode = "error"
    first = await ask_env.ask(question=f"{MARKER} first try?")
    assert first.status_code == 503
    [conv] = await ask_env.conversations(ask_env.owner)
    ask_env.llm.mode = "cite"
    r = await ask_env.ask(question=QUESTION, conversation_id=conv["id"])
    assert r.status_code == 200
    assert [m.role for m in ask_env.llm.calls[-1]] == ["system", "user"]


# ------------------------------------------------------------------ crash recovery
async def _stale_assistant(as_user: Any, owner: Any, ws: UUID, conversation_id: str) -> UUID:
    message_id = uuid4()
    async with as_user(owner.user_id) as s:
        await s.execute(
            text(
                "INSERT INTO messages (id, conversation_id, workspace_id, user_id, role, status) "
                "VALUES (:i, :c, :w, :u, 'assistant', 'streaming')"
            ),
            {"i": message_id, "c": conversation_id, "w": ws, "u": owner.user_id},
        )
    return message_id


async def _status(as_user: Any, actor: Any, message_id: UUID) -> tuple[str, str | None]:
    async with as_user(actor.user_id) as s:
        row = (
            await s.execute(
                text("SELECT status, error_code FROM messages WHERE id = :i"), {"i": message_id}
            )
        ).one()
    return row[0], row[1]


def _short_bound(ask_env: AskEnv) -> None:
    # interrupted bound = 2 x llm_timeout_seconds = 20 ms in these tests
    ask_env.app.state.settings = ask_env.app.state.settings.model_copy(
        update={"llm_timeout_seconds": 0.01}
    )


async def test_interrupted_messages_fail_lazily_on_read(ask_env: AskEnv, as_user: Any) -> None:
    conv = (
        await ask_env.api.post(ask_env.owner, f"/workspaces/{ask_env.ws}/conversations", {})
    ).json()
    stale = await _stale_assistant(as_user, ask_env.owner, ask_env.ws, conv["id"])
    # Another user's stale row in their own workspace must not be touched by this read.
    bob, ws_b = ask_env.corpus.b.owner, ask_env.corpus.b.workspace_id
    other = (await ask_env.api.post(bob, f"/workspaces/{ws_b}/conversations", {})).json()
    others_stale = await _stale_assistant(as_user, bob, ws_b, other["id"])

    # Within the bound (default 120 s) nothing changes.
    r = await ask_env.api.get(ask_env.owner, f"/workspaces/{ask_env.ws}/conversations/{conv['id']}")
    assert r.json()["messages"][0]["status"] == "streaming"

    _short_bound(ask_env)
    await asyncio.sleep(0.1)
    r = await ask_env.api.get(ask_env.owner, f"/workspaces/{ask_env.ws}/conversations/{conv['id']}")
    message = r.json()["messages"][0]
    assert (message["status"], message["error_code"]) == ("failed", "interrupted")
    assert message["completed_at"] is not None
    assert await _status(as_user, ask_env.owner, stale) == ("failed", "interrupted")
    assert await _status(as_user, bob, others_stale) == ("streaming", None)


async def test_interrupted_messages_fail_at_ask_start(ask_env: AskEnv, as_user: Any) -> None:
    conv = (
        await ask_env.api.post(ask_env.owner, f"/workspaces/{ask_env.ws}/conversations", {})
    ).json()
    stale = await _stale_assistant(as_user, ask_env.owner, ask_env.ws, conv["id"])
    _short_bound(ask_env)
    await asyncio.sleep(0.1)
    r = await ask_env.ask(conversation_id=conv["id"])
    assert r.status_code == 200
    assert await _status(as_user, ask_env.owner, stale) == ("failed", "interrupted")
    # The fresh answer of this very request is untouched.
    assert r.json()["assistant_message"]["status"] == "completed"


# ------------------------------------------------------------------ token usage
async def test_usage_is_recorded_when_the_provider_reports_it(ask_env: AskEnv) -> None:
    ask_env.llm.report_usage = True
    expected = {"prompt_tokens": 11, "completion_tokens": 7}
    json_msg = (await ask_env.ask()).json()["assistant_message"]
    assert json_msg["metadata"]["usage"] == expected
    sse_msg = parse_sse((await ask_env.ask(stream=True)).text)[-1][1]["message"]
    assert sse_msg["metadata"]["usage"] == expected


async def test_no_usage_key_when_not_reported(ask_env: AskEnv) -> None:
    msg = (await ask_env.ask()).json()["assistant_message"]
    assert "usage" not in msg["metadata"]
