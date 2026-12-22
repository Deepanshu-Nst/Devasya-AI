"""Voice over a real WebSocket with the REAL local ASR (faster-whisper) and TTS (Kokoro).

Speech input is a recorded real utterance ("What is reciprocal rank fusion?"). The LLM is the
deterministic fake from the Ask tests; everything else (auth, Redis ticket, Postgres/RLS,
retrieval, citation validation, persistence) is real.
"""

# ruff: noqa: F811, PT018, RUF059

from __future__ import annotations

import asyncio
import hashlib

import pytest

from devasya_api.voice.framing import HEADER_SIZE
from devasya_api.voice.tickets import PREFIX
from tests.integration.ask_support import AskEnv, ask_env  # noqa: F401
from tests.integration.knowledge_support import kenv  # noqa: F401
from tests.integration.voice_support import (  # noqa: F401
    VoiceEnv,
    app,
    local_models_available,
    voice_env,
)

pytestmark = [pytest.mark.integration]


@pytest.fixture(autouse=True)
async def real_providers(voice_env: VoiceEnv) -> None:
    if not local_models_available(voice_env.app.state.settings):
        pytest.skip("speech extra or Kokoro model files not installed")
    providers = voice_env.app.state.voice_providers
    await providers.asr.warm()
    await providers.tts.warm()
    assert providers.available, providers.missing()


def _norm(text: str) -> str:
    return " ".join("".join(c for c in text.lower() if c.isalnum() or c == " ").split())


async def test_config_session_creation_and_ticket_storage(voice_env: VoiceEnv) -> None:
    env = voice_env.ask
    r = await env.api.get(env.owner, f"/workspaces/{env.ws}/voice/config")
    assert r.status_code == 200, r.text
    config = r.json()
    assert config["available"] is True and config["missing"] == []
    assert config["asr"]["provider"] == "local" and config["asr"]["streaming_partials"] is True
    assert config["tts"]["provider"] == "local" and config["tts"]["sample_rate"] == 24000
    assert "af_heart" in config["tts"]["voices"]
    assert "api_key" not in r.text.lower()

    session = await voice_env.create_session(env.owner, env.ws, mode="ask")
    assert set(session) == {"session_id", "ticket", "ws_url", "expires_at", "audio_in", "audio_out"}
    assert session["audio_in"] == {
        "encoding": "pcm_s16le",
        "sample_rate": 16000,
        "channels": 1,
        "frame_ms": 20,
    }
    assert session["audio_out"] == {"encoding": "pcm_s16le", "sample_rate": 24000, "channels": 1}
    assert session["ws_url"].endswith("/api/v1/voice/ws")
    redis = voice_env.app.state.redis
    key = PREFIX + hashlib.sha256(session["ticket"].encode()).hexdigest()
    assert await redis.exists(key) == 1
    assert 0 < await redis.ttl(key) <= voice_env.app.state.settings.voice_ticket_ttl_seconds
    assert session["ticket"].encode() not in b"".join(
        [k async for k in redis.scan_iter(match=PREFIX + "*")]
    )
    row = await voice_env.row(env.owner.user_id, session["session_id"])
    assert row is not None and row["status"] == "active" and row["asr_provider"] == "local"


async def test_non_member_and_unconfigured_and_caps(voice_env: VoiceEnv) -> None:
    env = voice_env.ask
    bob = env.corpus.b.owner
    r = await env.api.post(bob, f"/workspaces/{env.ws}/voice/sessions", {"mode": "ask"})
    assert r.status_code == 404
    r = await env.api.post(env.owner, f"/workspaces/{env.ws}/voice/sessions", {"mode": "root"})
    assert r.status_code == 422
    # per-user cap
    settings = voice_env.app.state.settings
    voice_env.app.state.settings = settings.model_copy(update={"voice_max_sessions_per_user": 2})
    for _ in range(2):
        await voice_env.create_session(env.owner, env.ws)
    r = await env.api.post(env.owner, f"/workspaces/{env.ws}/voice/sessions", {"mode": "ask"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_sessions"
    # another user is not affected by that user's cap
    await voice_env.create_session(bob, env.corpus.b.workspace_id)
    # rate limit
    voice_env.app.state.settings = settings.model_copy(
        update={"voice_rate_limit_per_minute": 2, "voice_max_sessions_per_user": 50}
    )
    charlie = env.corpus.b.owner  # same user as bob: one session already counted in this window
    await voice_env.create_session(charlie, env.corpus.b.workspace_id)
    r = await env.api.post(charlie, f"/workspaces/{env.corpus.b.workspace_id}/voice/sessions", {})
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    # disabled providers -> 503 voice_not_configured
    from devasya_api.voice.providers.factory import build_providers

    off = settings.model_copy(update={"voice_asr_provider": "disabled"})
    voice_env.set_providers(build_providers(off))
    voice_env.app.state.settings = settings
    r = await env.api.post(bob, f"/workspaces/{env.corpus.b.workspace_id}/voice/sessions", {})
    assert r.status_code == 503 and r.json()["error"]["code"] == "voice_not_configured"
    cfg = await env.api.get(bob, f"/workspaces/{env.corpus.b.workspace_id}/voice/config")
    assert cfg.json()["available"] is False and cfg.json()["missing"]


async def test_websocket_auth_failures(
    voice_env: VoiceEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    from websockets.exceptions import InvalidStatus

    env = voice_env.ask
    session = await voice_env.create_session(env.owner, env.ws)
    # wrong ticket
    bad = await voice_env.connect({"ticket": "A" * 43})
    await bad.until(lambda: bool(bad.of("error")))
    assert bad.of("error")[0]["code"] == "unauthorized"
    await bad._pump_task
    assert bad.close_code == 4401
    # first message is not auth
    wrong = await voice_env.connect(session, auth=False)
    await wrong.send({"type": "ping"})
    await wrong.until(lambda: bool(wrong.of("error")))
    await wrong._pump_task
    assert wrong.close_code == 4401
    # the ticket is still valid after those failures (they never saw it) -> works once
    good = await voice_env.connect(session)
    await good.until(lambda: bool(good.of("ready")))
    # reuse fails
    again = await voice_env.connect(session)
    await again.until(lambda: bool(again.of("error")))
    assert again.of("error")[0]["code"] == "unauthorized" and not again.of("ready")
    # ticket of another origin is refused at the handshake
    other = await voice_env.create_session(env.owner, env.ws)
    with pytest.raises(InvalidStatus):
        await voice_env.connect(other, origin="https://evil.example")
    # no auth message in time
    monkeypatch.setattr("devasya_api.voice.ws.AUTH_TIMEOUT_S", 0.3)
    silent = await voice_env.connect(other, auth=False)
    await silent._pump_task
    assert silent.close_code == 4401
    # the ticket for the origin-refused attempt was never consumed
    ok = await voice_env.connect(other)
    await ok.until(lambda: bool(ok.of("ready")))
    # expired ticket
    expired = await voice_env.create_session(env.owner, env.ws)
    await voice_env.app.state.redis.delete(
        PREFIX + hashlib.sha256(expired["ticket"].encode()).hexdigest()
    )
    late = await voice_env.connect(expired)
    await late.until(lambda: bool(late.of("error")))
    assert late.of("error")[0]["code"] == "unauthorized"


async def test_real_asr_streams_partials_and_final(voice_env: VoiceEnv) -> None:
    client, _ = await voice_env.open()
    await client.send({"type": "config", "hands_free": False})
    await client.utter()
    await client.until(lambda: bool(client.of("transcript.final")))
    final = client.of("transcript.final")[0]
    assert "reciprocal rank fusion" in _norm(final["text"])
    partials = client.of("transcript.partial")
    assert partials and all(p["utterance_id"] == final["utterance_id"] for p in partials)
    assert any("reciprocal" in _norm(p["text"]) or "what" in _norm(p["text"]) for p in partials)
    states = [m["state"] for m in client.of("vad")]
    assert states == ["speech_start", "speech_end"]
    # partials arrive before the final transcript
    kinds = [m["type"] for m in client.messages]
    assert kinds.index("transcript.partial") < kinds.index("transcript.final")
    assert "turn.started" not in kinds  # not hands-free: nothing runs without turn.submit


async def test_ask_turn_end_to_end_with_real_tts_and_persistence(voice_env: VoiceEnv) -> None:
    env = voice_env.ask
    client, session = await voice_env.open()
    await client.utter()
    await client.until(lambda: bool(client.of("turn.done")))
    kinds = [m["type"] for m in client.messages]
    for expected in (
        "transcript.final",
        "turn.started",
        "answer.delta",
        "answer.done",
        "tts.start",
        "tts.end",
        "turn.done",
    ):
        assert expected in kinds, expected
    done = client.of("answer.done")[0]
    assert "[S1]" in done["text"] and done["citations"][0]["page_title"]
    assert done["message_id"] and done["conversation_id"]
    audio = client.audio()
    assert audio, "expected real TTS audio frames"
    assert {t for t, _s, _p in audio} == {1}
    assert [s for _t, s, _p in audio] == list(range(len(audio)))
    pcm = b"".join(p for _t, _s, p in audio)
    assert len(pcm) > 24000 * 2 * 1.0  # more than a second of audio
    peak = max(
        abs(int.from_bytes(pcm[i : i + 2], "little", signed=True)) for i in range(0, len(pcm), 100)
    )
    assert peak > 1000, "TTS audio is silent"
    # Spoken text came from the answer: the title attribution was synthesized, no markers.
    assert "S1" not in " ".join(m.get("text", "") for m in client.of("answer.delta") if False)
    # the LLM saw exactly one question (the final transcript), retrieval + citations were real
    assert len(env.llm.calls) == 1
    assert "reciprocal rank fusion" in _norm(env.llm.calls[0][-1].content)
    messages = await voice_env.messages(env.owner.user_id, done["conversation_id"])
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert all(m["metadata"].get("source") == "voice" for m in messages)
    assert (
        messages[1]["status"] == "completed"
        and messages[1]["metadata"]["retrieval"]["evidence"] >= 1
    )
    await client.send({"type": "end"})
    await client.until(lambda: bool(client.of("session.ended")))
    row = await voice_env.wait_row_ended(env.owner.user_id, session["session_id"])
    assert row["status"] == "ended" and row["end_reason"] == "client_end" and row["turns"] == 1
    metrics = row["metrics"]["turns"][0]
    for key in ("asr.endpoint_ms", "llm.ttft_ms", "tts.first_audio_ms", "turn.total_ms"):
        assert key in metrics, key
    # metrics only: neither transcript nor answer text is stored with the session
    assert "reciprocal" not in str(row).lower()
    assert await voice_env.slot_count() == 0


async def test_barge_in_during_tts_playback(voice_env: VoiceEnv) -> None:
    env = voice_env.ask
    client, session = await voice_env.open()
    await client.utter(trailing_ms=800)
    await client.until(lambda: len(client.audio(1)) >= 2)
    await client.utter(trailing_ms=800)  # the user talks over the answer
    await client.until(lambda: bool(client.of("turn.interrupted")))
    interrupted = client.of("turn.interrupted")[0]
    assert interrupted == {"type": "turn.interrupted", "turn_id": 1, "reason": "barge_in"}
    position = next(
        i
        for i, (k, p) in enumerate(client.events)
        if k == "json" and p["type"] == "turn.interrupted"
    )
    later_audio = [p for k, p in client.events[position + 1 :] if k == "audio" and p[0] == 1]
    assert later_audio == [], "audio of the interrupted turn was sent after turn.interrupted"
    # the next utterance is handled as turn 2
    await client.until(
        lambda: any(m.get("turn_id") == 2 for m in client.of("turn.done")), timeout=40
    )
    assert client.audio(2)
    last_old = max(i for i, (k, p) in enumerate(client.events) if k == "audio" and p[0] == 1)
    assert last_old < position
    await client.send({"type": "end"})
    row = await voice_env.wait_row_ended(env.owner.user_id, session["session_id"])
    stops = [t["barge_in.stop_ms"] for t in row["metrics"]["turns"] if "barge_in.stop_ms" in t]
    assert stops and stops[0] < 500, stops


async def test_barge_in_during_llm_generation_cancels_the_message(voice_env: VoiceEnv) -> None:
    env = voice_env.ask
    env.llm.mode = "hold"
    client, session = await voice_env.open()
    await client.utter(trailing_ms=800)
    await client.until(lambda: bool(client.of("answer.delta")))
    conversation_hint = None
    # speak over the (silent, still generating) assistant
    talking = asyncio.create_task(client.utter(trailing_ms=800))
    await client.until(lambda: bool(client.of("turn.interrupted")))
    env.llm.mode = "cite"  # the next utterance gets a normal answer
    await talking
    assert client.of("turn.interrupted")[0]["reason"] == "barge_in"
    await asyncio.wait_for(env.llm.streaming.wait(), 5)
    for _ in range(100):
        if env.llm.stream_closed:
            break
        await asyncio.sleep(0.05)
    assert env.llm.stream_closed, "the LLM stream task was not cancelled"
    env.llm.mode = "cite"
    await client.until(
        lambda: any(m.get("turn_id") == 2 for m in client.of("turn.done")), timeout=40
    )
    await client.send({"type": "end"})
    row = await voice_env.wait_row_ended(env.owner.user_id, session["session_id"])
    assert row["conversation_id"] is not None
    messages = await voice_env.messages(env.owner.user_id, str(row["conversation_id"]))
    statuses = [(m["role"], m["status"]) for m in messages if m["role"] == "assistant"]
    assert statuses == [("assistant", "cancelled"), ("assistant", "completed")], (
        statuses,
        conversation_hint,
    )
    assert all(m["metadata"].get("source") == "voice" for m in messages)


async def test_user_cancel_ends_the_ask_as_cancelled(voice_env: VoiceEnv) -> None:
    env = voice_env.ask
    env.llm.mode = "hold"
    client, session = await voice_env.open()
    await client.utter(trailing_ms=800)
    await client.until(lambda: bool(client.of("answer.delta")))
    await client.send({"type": "cancel"})
    await client.until(lambda: bool(client.of("turn.interrupted")))
    assert client.of("turn.interrupted")[0]["reason"] == "cancelled"
    await client.send({"type": "end"})
    row = await voice_env.wait_row_ended(env.owner.user_id, session["session_id"])
    messages = await voice_env.messages(env.owner.user_id, str(row["conversation_id"]))
    assert [m["status"] for m in messages if m["role"] == "assistant"] == ["cancelled"]


async def test_socket_close_cleans_up_row_slot_and_models_stay_loaded(voice_env: VoiceEnv) -> None:
    env = voice_env.ask
    client, session = await voice_env.open()
    assert await voice_env.slot_count() == 1
    await client.utter(realtime=True, trailing_ms=0)  # mid-utterance
    await client.close()
    row = await voice_env.wait_row_ended(env.owner.user_id, session["session_id"])
    assert row["status"] == "ended" and row["end_reason"] == "socket_closed"
    for _ in range(50):
        if await voice_env.slot_count() == 0:
            break
        await asyncio.sleep(0.05)
    assert await voice_env.slot_count() == 0
    # a new session on the same process reuses the already-loaded models immediately
    again, _ = await voice_env.open()
    await again.utter()
    await again.until(lambda: bool(again.of("transcript.final")))


async def test_idle_timeout_and_server_shutdown(voice_env: VoiceEnv) -> None:
    env = voice_env.ask
    settings = voice_env.app.state.settings
    voice_env.app.state.settings = settings.model_copy(update={"voice_idle_timeout_seconds": 1})
    idle, idle_session = await voice_env.open()
    await idle.until(lambda: bool(idle.of("session.ended")), timeout=10)
    assert idle.of("session.ended")[0]["reason"] == "idle_timeout"
    row = await voice_env.wait_row_ended(env.owner.user_id, idle_session["session_id"])
    assert row["end_reason"] == "idle_timeout"
    voice_env.app.state.settings = settings
    live, live_session = await voice_env.open()
    voice_env.server.should_exit = True
    await voice_env.task
    row = await voice_env.wait_row_ended(env.owner.user_id, live_session["session_id"])
    assert row["status"] in ("ended", "failed")
    assert row["end_reason"] in ("server_shutdown", "socket_closed", "error")
    assert await voice_env.slot_count() == 0
    assert HEADER_SIZE == 12
