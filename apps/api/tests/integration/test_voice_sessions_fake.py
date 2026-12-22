"""Voice sessions over a real WebSocket using the labelled FAKE ASR/TTS/VAD test doubles.

These cover failure and isolation paths that need deterministic transcripts. Real-model
behaviour is covered by ``test_voice_realtime.py``.
"""

# ruff: noqa: F811, PT018

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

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
    assert "Delegate" in client.of("answer.done")[0]["text"]
    assert env.llm.calls == []
    assert client.of("answer.done")[0]["message_id"] is None
    await asyncio.sleep(0)
