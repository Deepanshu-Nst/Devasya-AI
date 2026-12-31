"""Voice sessions over a real WebSocket using the labelled FAKE ASR/TTS/VAD test doubles.

These cover failure and isolation paths that need deterministic transcripts. Real-model
behaviour is covered by ``test_voice_realtime.py``.
"""

# ruff: noqa: F811, PT018

from __future__ import annotations

import asyncio
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import text

from devasya_api.voice.ports import RunEventView
from devasya_api.voice.providers.factory import VoiceProviders
from devasya_api.voice.providers.fake import FakeASR, FakeTTS, FakeVAD
from tests.integration.ask_support import AskEnv, ask_env  # noqa: F401
from tests.integration.knowledge_support import kenv  # noqa: F401
from tests.integration.voice_support import VoiceEnv, app, voice_env  # noqa: F401
from tests.unit.voice_runtime_support import FakeAgents, FakeChangesets

pytestmark = pytest.mark.integration


def use_fakes(env: VoiceEnv, asr: FakeASR) -> None:
    env.set_providers(VoiceProviders(asr, FakeTTS(), FakeVAD()))


async def test_config_labels_fake_providers(voice_env: VoiceEnv) -> None:
    use_fakes(voice_env, FakeASR())
    ask = voice_env.ask
    config = (await ask.api.get(ask.owner, f"/workspaces/{ask.ws}/voice/config")).json()
    assert config["asr"]["fake"] is True and config["tts"]["fake"] is True
    assert config["asr"]["provider"] == "fake"


async def test_asr_failure_is_reported_and_disconnect_cleans_up(voice_env: VoiceEnv) -> None:
    asr = FakeASR(fail_after_bytes=32000)
    use_fakes(voice_env, asr)
    owner = voice_env.ask.owner
    client, session = await voice_env.open()
    await client.utter(trailing_ms=300)
    await client.until(lambda: bool(client.of("error")))
    assert client.of("error")[0]["code"] == "asr_failed"
    assert not client.of("session.ended")  # the session survives a provider failure
    await client.close()
    row = await voice_env.wait_row_ended(owner.user_id, session["session_id"])
    assert row["end_reason"] == "socket_closed"
    assert all(s._callback is None for s in asr.streams)
    assert await voice_env.slot_count() == 0


async def test_two_users_do_not_see_each_other(voice_env: VoiceEnv) -> None:
    use_fakes(voice_env, FakeASR())
    env = voice_env.ask
    alice, bob = env.owner, env.corpus.b.owner
    a, sa = await voice_env.open(alice, env.ws)
    b, sb = await voice_env.open(bob, env.corpus.b.workspace_id)
    assert sa["session_id"] != sb["session_id"]
    for c in (a, b):
        await c.send({"type": "config", "hands_free": False})
        await c.utter(realtime=False, trailing_ms=1000)
    await a.until(lambda: bool(a.of("transcript.final")))
    await b.until(lambda: bool(b.of("transcript.final")))
    await a.send(
        {
            "type": "turn.submit",
            "utterance_id": a.of("transcript.final")[0]["utterance_id"],
            "text": "How does reciprocal rank fusion work?",
            "mode": "ask",
        }
    )
    await b.send(
        {
            "type": "turn.submit",
            "utterance_id": b.of("transcript.final")[0]["utterance_id"],
            "text": "What is the zebra tomato budget?",
            "mode": "ask",
        }
    )
    await a.until(lambda: bool(a.of("turn.done")))
    await b.until(lambda: bool(b.of("turn.done")))
    ca, cb = a.of("answer.done")[0], b.of("answer.done")[0]
    assert ca["conversation_id"] != cb["conversation_id"]
    pages_a = {c["page_id"] for c in ca["citations"]}
    pages_b = {c["page_id"] for c in cb["citations"]}
    assert pages_a and pages_b and pages_a.isdisjoint(pages_b)
    assert pages_a <= {str(p) for p in env.corpus.a.pages.values()}
    assert pages_b <= {str(p) for p in env.corpus.b.pages.values()}
    ma = await voice_env.messages(alice.user_id, ca["conversation_id"])
    mb = await voice_env.messages(bob.user_id, cb["conversation_id"])
    assert ma[0]["content"] == "How does reciprocal rank fusion work?"
    assert mb[0]["content"] == "What is the zebra tomato budget?"
    # Bob cannot read Alice's voice session row or conversation (RLS), and vice versa.
    assert await voice_env.row(bob.user_id, sa["session_id"]) is None
    assert await voice_env.messages(bob.user_id, ca["conversation_id"]) == []
    # no cross-talk: every turn/answer a socket saw belongs to its own turn list
    assert {m["turn_id"] for m in a.of("turn.started")} == {1}
    assert all("zebra tomato budget" not in str(m).lower() for m in a.messages)
    assert all("how does reciprocal" not in str(m).lower() for m in b.messages)


async def test_delegate_over_websocket_with_voice_approval(voice_env: VoiceEnv) -> None:
    asr = FakeASR(["rename the roadmap page", "yes"])
    use_fakes(voice_env, asr)
    cs = uuid4()
    agents = FakeAgents(
        [
            RunEventView(1, "plan", {"steps": [{"index": 0}]}),
            RunEventView(2, "approval.waiting", {"changeset_ids": [str(cs)]}),
        ]
    )
    changesets = FakeChangesets([cs])
    voice_env.app.state.voice_agent_port = agents
    voice_env.app.state.voice_changeset_port = changesets
    client, _ = await voice_env.open(mode="delegate")
    await client.utter(realtime=False)
    await client.until(lambda: bool(client.of("changeset.pending")))
    pending = client.of("changeset.pending")[0]
    assert pending["changeset_id"] == str(cs) and agents.created
    assert changesets.calls == []
    await client.until(lambda: bool(client.of("turn.done")) and len(client.of("turn.done")) >= 2)
    await client.utter(realtime=False)
    await client.until(lambda: bool(client.of("changeset.decided")))
    assert client.of("changeset.decided")[0]["status"] == "applied"
    assert changesets.calls == [("approve", cs)]
    await client.send({"type": "end"})


async def test_ask_mode_modification_never_writes(voice_env: VoiceEnv) -> None:
    use_fakes(voice_env, FakeASR(["delete the old planning page"]))
    env = voice_env.ask
    client, _ = await voice_env.open()
    await client.utter(realtime=False)
    await client.until(lambda: bool(client.of("turn.done")))
    assert "message box" in client.of("answer.done")[0]["text"]
    assert env.llm.calls == []
    assert client.of("answer.done")[0]["message_id"] is None
    await asyncio.sleep(0)


async def test_client_routing_waits_for_the_client_and_speaks_fixed_acks(
    voice_env: VoiceEnv,
) -> None:
    """V0/V1 chat: the client routes each transcript (answer, save, task) itself."""
    use_fakes(
        voice_env,
        FakeASR(["save this as a page", "delete the old planning page", "how does fusion work"]),
    )
    env = voice_env.ask
    client, _ = await voice_env.open()
    await client.send({"type": "config", "hands_free": True, "client_routing": True})
    await client.utter(realtime=False)
    await client.until(lambda: bool(client.of("transcript.final")))
    await asyncio.sleep(0.2)
    assert client.of("turn.started") == []  # nothing is auto-submitted
    first = client.of("transcript.final")[0]["utterance_id"]
    await client.send({"type": "turn.ack", "utterance_id": first, "outcome": "saved"})
    await client.until(lambda: bool(client.of("turn.done")))
    assert client.of("answer.done")[0]["text"] == "Done. I saved that as a page."
    assert client.of("answer.done")[0]["message_id"] is None
    # The client chooses an outcome, never free text; an utterance is handled only once.
    await client.send({"type": "turn.ack", "utterance_id": first, "outcome": "saved"})
    await client.send({"type": "turn.ack", "utterance_id": first, "outcome": "anything"})
    await client.until(lambda: len(client.of("error")) >= 2)
    assert [e["code"] for e in client.of("error")[:2]] == ["unknown_utterance", "invalid_ack"]

    # A modification phrase the client chose to answer is answered, not second-guessed.
    await client.utter(realtime=False)
    await client.until(lambda: len(client.of("transcript.final")) >= 2)
    second = client.of("transcript.final")[1]
    await client.send(
        {
            "type": "turn.submit",
            "utterance_id": second["utterance_id"],
            "text": second["text"],
            "mode": "ask",
        }
    )
    await client.until(lambda: len(client.of("turn.done")) >= 2)
    assert "message box" not in client.of("answer.done")[1]["text"]
    assert client.of("answer.done")[1]["message_id"] is not None
    assert len(env.llm.calls) == 1

    # M10: a spoken save or task waits for a confirm on screen. The prompt keeps the
    # utterance open; cancelling it speaks a fixed line and nothing else happens.
    await client.utter(realtime=False)
    await client.until(lambda: len(client.of("transcript.final")) >= 3)
    third = client.of("transcript.final")[2]["utterance_id"]
    await client.send({"type": "turn.ack", "utterance_id": third, "outcome": "confirm_on_screen"})
    await client.until(lambda: len(client.of("turn.done")) >= 3)
    await client.send({"type": "turn.ack", "utterance_id": third, "outcome": "cancelled"})
    await client.until(lambda: len(client.of("turn.done")) >= 4)
    assert [m["text"] for m in client.of("answer.done")[2:4]] == [
        "Please check what I heard on screen and confirm it there.",
        "Okay, I didn't do anything.",
    ]
    assert len(env.llm.calls) == 1
    await client.send({"type": "end"})


# ---------------------------------------------------------------- G2: access revocation


async def _add_member(voice_env: VoiceEnv, make_actor: Any, as_user: Any, role: str) -> Any:
    env = voice_env.ask
    member = make_actor(f"Mira{uuid4().hex[:6]}")
    await env.api.bootstrap(member)
    async with as_user(env.owner.user_id) as s:
        await s.execute(
            text("INSERT INTO memberships (workspace_id, user_id, role) VALUES (:w, :u, :r)"),
            {"w": env.ws, "u": member.user_id, "r": role},
        )
    return member


async def _listening(voice_env: VoiceEnv) -> None:
    watcher = voice_env.app.state.voice_access_watcher
    await asyncio.wait_for(watcher.listening.wait(), 10)


async def test_removed_member_voice_session_ends_promptly(
    voice_env: VoiceEnv, make_actor: Any, as_user: Any
) -> None:
    use_fakes(voice_env, FakeASR())
    env = voice_env.ask
    member = await _add_member(voice_env, make_actor, as_user, "editor")
    client, _session = await voice_env.open(member, env.ws)
    await _listening(voice_env)
    await client.send({"type": "config", "hands_free": False})
    await client.utter(realtime=False, trailing_ms=1000)
    await client.until(lambda: bool(client.of("transcript.final")))
    # A turn is in flight when the owner removes the member.
    await client.send(
        {
            "type": "turn.submit",
            "utterance_id": client.of("transcript.final")[0]["utterance_id"],
            "text": "How does reciprocal rank fusion work?",
            "mode": "ask",
        }
    )
    started = asyncio.get_running_loop().time()
    r = await env.api.delete(env.owner, f"/workspaces/{env.ws}/members/{member.user_id}")
    assert r.status_code == 204, r.text
    await client.until(lambda: bool(client.of("session.ended")), timeout=10)
    assert asyncio.get_running_loop().time() - started < 5  # not the idle/session timeout
    assert client.of("session.ended")[0]["reason"] == "access_revoked"
    assert any(e["code"] == "access_revoked" for e in client.of("error"))
    await asyncio.sleep(0.3)
    assert client.ws.close_code is not None  # the server closed the socket
    assert await voice_env.slot_count() == 0  # the session slot was released
    assert voice_env.app.state.voice_registry.count() == 0
    # The removed member cannot start another session.
    r = await env.api.post(member, f"/workspaces/{env.ws}/voice/sessions", {"mode": "ask"})
    assert r.status_code == 404


async def test_role_change_keeps_the_session_and_owner_session_is_untouched(
    voice_env: VoiceEnv, make_actor: Any, as_user: Any
) -> None:
    use_fakes(voice_env, FakeASR())
    env = voice_env.ask
    member = await _add_member(voice_env, make_actor, as_user, "editor")
    mine, _ = await voice_env.open(member, env.ws)
    owners, _ = await voice_env.open(env.owner, env.ws)
    await _listening(voice_env)
    r = await env.api.patch(
        env.owner, f"/workspaces/{env.ws}/members/{member.user_id}", {"role": "viewer"}
    )
    assert r.status_code == 200, r.text
    await asyncio.sleep(1.0)
    assert not mine.of("session.ended")  # a role change is re-checked, not a removal
    r = await env.api.delete(env.owner, f"/workspaces/{env.ws}/members/{member.user_id}")
    assert r.status_code == 204
    await mine.until(lambda: bool(mine.of("session.ended")), timeout=10)
    await asyncio.sleep(0.5)
    assert not owners.of("session.ended")  # only the removed member's session ends
    await owners.send({"type": "ping"})
    await owners.until(lambda: bool(owners.of("pong")))


async def test_member_removed_between_ticket_and_connect_is_refused(
    voice_env: VoiceEnv, make_actor: Any, as_user: Any
) -> None:
    use_fakes(voice_env, FakeASR())
    env = voice_env.ask
    member = await _add_member(voice_env, make_actor, as_user, "editor")
    session = await voice_env.create_session(member, env.ws)
    r = await env.api.delete(env.owner, f"/workspaces/{env.ws}/members/{member.user_id}")
    assert r.status_code == 204
    client = await voice_env.connect(session)
    await client.until(lambda: bool(client.of("error")), timeout=10)
    assert client.of("error")[0]["code"] == "access_revoked"
    assert not client.of("ready")
    for _ in range(100):  # the slot is released right after the refusal is sent
        if await voice_env.slot_count() == 0:
            break
        await asyncio.sleep(0.05)
    assert await voice_env.slot_count() == 0


async def test_unconnected_session_slot_expires_with_its_ticket(voice_env: VoiceEnv) -> None:
    """A client that never opens the socket must not hold a slot for the whole session."""
    import time

    use_fakes(voice_env, FakeASR())
    settings = voice_env.app.state.settings
    redis = voice_env.app.state.redis
    session = await voice_env.create_session(voice_env.ask.owner, voice_env.ask.ws)
    score = await redis.zscore("devasya:voice:sessions", session["session_id"])
    assert score is not None
    assert score <= time.time() + settings.voice_ticket_ttl_seconds + 16
    client = await voice_env.connect(session)
    await client.until(lambda: bool(client.of("ready")))
    extended = await redis.zscore("devasya:voice:sessions", session["session_id"])
    assert extended is not None
    assert extended >= time.time() + settings.voice_session_timeout_seconds
    await client.close()
