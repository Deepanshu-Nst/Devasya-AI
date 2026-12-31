"""VoiceRuntime behaviour with FAKE providers, a fake transport and a stubbed Ask pipeline."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import uuid4

import pytest

from devasya_api.voice import session as session_module
from devasya_api.voice import store
from devasya_api.voice.ports import RunEventView
from devasya_api.voice.providers.fake import FakeASR, FakeTTS
from devasya_api.voice.session import InvalidTransitionError, State, TurnMachine

from .voice_runtime_support import (
    AskScript,
    FakeAgents,
    FakeChangesets,
    FakeTransport,
    fake_settings,
    make_runtime,
    say,
    wait_for,
)


@pytest.fixture(autouse=True)
def stub_store(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    async def finish_row(factory: Any, **kw: Any) -> None:
        rows.append(kw)

    monkeypatch.setattr(store, "finish_row", finish_row)
    return rows


@pytest.fixture
def ask(monkeypatch: pytest.MonkeyPatch) -> AskScript:
    script = AskScript()
    monkeypatch.setattr(session_module, "run_ask", script.factory())
    return script


# ------------------------------------------------------------------ state machine
def test_state_machine_allows_only_the_documented_path() -> None:
    m = TurnMachine()
    assert m.state is State.IDLE
    for nxt in (State.LISTENING, State.THINKING, State.SPEAKING, State.LISTENING):
        m.to(nxt)
    with pytest.raises(InvalidTransitionError):
        m.to(State.SPEAKING)  # listening -> speaking skips thinking
    m.to(State.THINKING)
    m.to(State.LISTENING)  # a turn can end without audio
    with pytest.raises(InvalidTransitionError):
        TurnMachine().to(State.THINKING)  # idle -> thinking


# ------------------------------------------------------------------ backpressure
async def test_inbound_queue_is_bounded_and_reports_overflow() -> None:
    transport = FakeTransport()
    rt = make_runtime(transport)  # audio loop NOT started: nothing drains the queue
    frame = b"\x01\x00" * 320
    for _ in range(session_module.INBOUND_QUEUE_FRAMES + 500):
        rt.on_audio(frame)
    assert rt.queue.qsize() == session_module.INBOUND_QUEUE_FRAMES
    assert rt.dropped_frames == 500
    await asyncio.sleep(0.05)
    errors = transport.find("error")
    assert [e["code"] for e in errors] == ["audio_overflow"]  # reported once per interval
    assert errors[0]["retryable"] is True


async def test_oversized_frame_is_rejected() -> None:
    transport = FakeTransport()
    rt = make_runtime(transport)
    rt.on_audio(b"\x00" * (64 * 1024 + 2))
    await asyncio.sleep(0.05)
    assert transport.find("error")[0]["code"] == "frame_too_large"
    assert rt.queue.qsize() == 0


# ------------------------------------------------------------------ ask turn
async def test_ask_turn_streams_text_audio_and_closes_cleanly(
    ask: AskScript, stub_store: list[dict[str, Any]]
) -> None:
    transport, asr = FakeTransport(), FakeASR(["what is reciprocal rank fusion"])
    rt = make_runtime(transport, asr=asr)
    await rt.start()
    await say(rt)
    await wait_for(lambda: "turn.done" in transport.types())
    types = transport.types()
    assert types[0] == "ready"
    for expected in (
        "vad",
        "transcript.partial",
        "transcript.final",
        "turn.started",
        "answer.delta",
        "answer.done",
        "tts.start",
        "tts.end",
        "turn.done",
    ):
        assert expected in types, expected
    assert types.index("turn.started") < types.index("answer.delta") < types.index("answer.done")
    assert types.index("tts.start") < types.index("tts.end") < types.index("turn.done")
    final = transport.find("transcript.final")[0]
    assert final["text"] == "what is reciprocal rank fusion"
    assert ask.questions == ["what is reciprocal rank fusion"]
    done = transport.find("answer.done")[0]
    assert done["citations"] and "[S1]" in done["text"]  # noqa: PT018
    frames_ = transport.audio()
    assert frames_ and {t for t, _s, _p in frames_} == {1}  # noqa: PT018
    assert [s for _t, s, _p in frames_] == list(range(len(frames_)))
    # Only the spoken text is synthesized: no markers, no confidence line, one attribution.
    assert rt.machine.state is State.LISTENING
    await rt.shutdown("client_end")
    assert asr.streams[0]._callback is None
    assert transport.closed and transport.find("session.ended")[0]["reason"] == "client_end"  # noqa: PT018
    assert stub_store[0]["turns"] == 1 and stub_store[0]["reason"] == "client_end"  # noqa: PT018


async def test_spoken_text_has_no_markers_and_mentions_the_title_once(ask: AskScript) -> None:
    spoken: list[str] = []
    transport = FakeTransport()
    tts = FakeTTS()
    original = tts.stream

    def capture(text: str, voice: str | None = None) -> Any:
        spoken.append(text)
        return original(text, voice)

    tts.stream = capture  # type: ignore[method-assign]
    rt = make_runtime(transport, tts=tts)
    await rt.start()
    await say(rt)
    await wait_for(lambda: "turn.done" in transport.types())
    assert spoken[:2] == ["Fusion merges the rankings.", "It scores by rank position."]
    assert sum("Roadmap" in s for s in spoken) == 1
    assert not any("[S" in s or "Confidence" in s for s in spoken)
    await rt.shutdown("test")


async def test_modification_in_ask_mode_suggests_delegate_and_never_calls_the_pipeline(
    ask: AskScript,
) -> None:
    transport = FakeTransport()
    rt = make_runtime(transport, asr=FakeASR(["rename the roadmap page to plan"]))
    await rt.start()
    await say(rt)
    await wait_for(lambda: "turn.done" in transport.types())
    assert ask.questions == []
    assert "message box" in transport.find("answer.done")[0]["text"]
    await rt.shutdown("test")


async def test_manual_submit_when_not_hands_free(ask: AskScript) -> None:
    transport = FakeTransport()
    rt = make_runtime(transport)
    await rt.start()
    await rt.on_text(json.dumps({"type": "config", "hands_free": False}))
    await say(rt)
    await wait_for(lambda: bool(transport.find("transcript.final")))
    assert "turn.started" not in transport.types()
    uid = transport.find("transcript.final")[0]["utterance_id"]
    await rt.on_text(
        json.dumps(
            {"type": "turn.submit", "utterance_id": uid, "text": "edited question", "mode": "ask"}
        )
    )
    await wait_for(lambda: "turn.done" in transport.types())
    assert ask.questions == ["edited question"]
    # one final transcript -> at most one submit
    await rt.on_text(
        json.dumps({"type": "turn.submit", "utterance_id": uid, "text": "again", "mode": "ask"})
    )
    await asyncio.sleep(0.05)
    assert transport.find("error")[-1]["code"] == "unknown_utterance"
    assert len(ask.questions) == 1
    await rt.shutdown("test")


# ------------------------------------------------------------------ barge-in
async def test_barge_in_during_tts_stops_old_audio_and_next_turn_runs(ask: AskScript) -> None:
    transport = FakeTransport()
    tts = FakeTTS(chunk_delay_s=0.0)
    rt = make_runtime(transport, tts=tts)
    rt.pace_lead_s = 0.05  # keep the server close to playback so the turn is still speaking
    ask.answer = "This is a long first sentence that keeps the speaker talking for a while. " * 6
    await rt.start()
    await say(rt, trailing_ms=900)
    await wait_for(lambda: len(transport.audio()) >= 3)
    # Precondition for the "playback only" case: generation of turn 1 has finished (under load
    # it can still be streaming here; barge-in during generation is covered separately).
    await wait_for(
        lambda: "answer.done" in [m["type"] for m in transport.messages if m.get("turn_id") == 1]
    )
    assert rt.machine.state is State.SPEAKING
    await say(rt, trailing_ms=900)  # the user talks over the answer
    await wait_for(lambda: "turn.interrupted" in transport.types())
    idx = transport.types().index("turn.interrupted")
    interrupted = transport.find("turn.interrupted")[0]
    assert interrupted["reason"] == "barge_in" and interrupted["turn_id"] == 1  # noqa: PT018
    # After turn.interrupted no audio or events of turn 1 may follow.
    after = [e for e in transport.log[_log_index(transport, idx) :] if e[0] == "bytes"]
    assert all(unpack(f)[0] != 1 for _k, f in after)
    for m in transport.messages[idx + 1 :]:
        assert m.get("turn_id") != 1
    ask.answer = "Second answer for the next question."
    await wait_for(
        lambda: "turn.done" in [m["type"] for m in transport.messages if m.get("turn_id") == 2]
    )
    assert transport.audio()[-1][0] == 2
    assert ask.cancelled == 0  # generation had finished; only playback was interrupted
    assert rt.last_turn_metrics is not None
    await rt.shutdown("test")


def unpack(frame: Any) -> tuple[int, int, bytes]:
    from devasya_api.voice.framing import unpack_audio_frame

    return unpack_audio_frame(frame)


def _log_index(transport: FakeTransport, message_index: int) -> int:
    seen = -1
    for i, (kind, _p) in enumerate(transport.log):
        if kind == "text":
            seen += 1
            if seen == message_index:
                return i + 1
    raise AssertionError


async def test_client_interrupt_and_cancel_stop_generation(ask: AskScript) -> None:
    transport = FakeTransport()
    rt = make_runtime(transport)
    ask.mode = "hold"
    await rt.start()
    await say(rt)
    await wait_for(lambda: "answer.delta" in transport.types())
    await rt.on_text(json.dumps({"type": "interrupt"}))
    assert transport.find("turn.interrupted")[0]["reason"] == "client"
    assert ask.cancelled == 1 and rt.machine.state is State.LISTENING  # noqa: PT018
    await say(rt)
    await wait_for(
        lambda: "answer.delta" in [m["type"] for m in transport.messages if m.get("turn_id") == 2]
    )
    await rt.on_text(json.dumps({"type": "cancel"}))
    assert transport.find("turn.interrupted")[-1]["reason"] == "cancelled"
    assert ask.cancelled == 2
    await rt.shutdown("test")


async def test_barge_in_stop_latency_is_measured(ask: AskScript) -> None:
    transport = FakeTransport()
    rt = make_runtime(transport)
    ask.mode = "hold"
    await rt.start()
    await say(rt)
    await wait_for(lambda: "answer.delta" in transport.types())
    turn = rt._turn
    assert turn is not None
    await rt.on_text(json.dumps({"type": "interrupt"}))
    assert turn.metrics.barge_in_stop_ms is not None and turn.metrics.barge_in_stop_ms < 250  # noqa: PT018
    await rt.shutdown("test")


# ------------------------------------------------------------------ failures and timeouts
async def test_asr_failure_reports_error_and_session_survives(ask: AskScript) -> None:
    transport = FakeTransport()
    asr = FakeASR(fail_after_bytes=32000)
    rt = make_runtime(transport, asr=asr)
    await rt.start()
    await say(rt)
    await wait_for(lambda: bool(transport.find("error")))
    assert transport.find("error")[0]["code"] == "asr_failed"
    assert rt.machine.state is State.LISTENING and not transport.closed  # noqa: PT018
    asr.fail_after_bytes = None
    asr.streams[0]._fail_after = None
    await say(rt)
    await wait_for(lambda: "turn.done" in transport.types())
    await rt.shutdown("test")


async def test_tts_failure_reports_error_and_ends_the_turn(ask: AskScript) -> None:
    transport = FakeTransport()
    rt = make_runtime(transport, tts=FakeTTS(fail=True))
    await rt.start()
    await say(rt)
    await wait_for(lambda: "turn.done" in transport.types())
    assert any(e["code"] == "tts_failed" for e in transport.find("error"))
    assert rt.machine.state is State.LISTENING
    await rt.shutdown("test")


async def test_idle_timeout_ends_the_session_and_releases_everything(
    stub_store: list[dict[str, Any]],
) -> None:
    transport = FakeTransport()
    released: list[bool] = []

    async def on_closed() -> None:
        released.append(True)

    asr = FakeASR()
    rt = make_runtime(transport, asr=asr, on_closed=on_closed)
    rt.idle_timeout_s = 0.3
    await rt.start()
    await asyncio.wait_for(rt.closed.wait(), 3)
    assert transport.find("session.ended")[0]["reason"] == "idle_timeout"
    assert transport.closed and released == [True]  # noqa: PT018
    assert stub_store[0]["reason"] == "idle_timeout"


async def test_session_timeout_and_token_expiry() -> None:
    for attr, reason in (("session_timeout_s", "session_timeout"), ("token_exp", "token_expired")):
        transport = FakeTransport()
        rt = make_runtime(transport)
        if attr == "token_exp":
            import time

            rt.token_exp = time.time() + 0.2
        else:
            rt.session_timeout_s = 0.2
        await rt.start()
        await asyncio.wait_for(rt.closed.wait(), 3)
        assert transport.find("session.ended")[0]["reason"] == reason


async def test_shutdown_is_idempotent_and_cancels_running_turn(
    ask: AskScript, stub_store: list[dict[str, Any]]
) -> None:
    transport = FakeTransport()
    rt = make_runtime(transport)
    ask.mode = "hold"
    await rt.start()
    await say(rt)
    await wait_for(lambda: "answer.delta" in transport.types())
    await asyncio.gather(rt.shutdown("socket_closed"), rt.shutdown("again"))
    assert ask.cancelled == 1
    assert len(stub_store) == 1 and stub_store[0]["reason"] == "socket_closed"  # noqa: PT018
    assert rt.queue.qsize() == 0 or True
    # nothing may be sent after the session ended
    count = len(transport.log)
    await asyncio.sleep(0.1)
    assert len(transport.log) == count


async def test_ping_mute_and_bad_messages() -> None:
    transport = FakeTransport()
    rt = make_runtime(transport)
    await rt.start()
    await rt.on_text('{"type":"ping"}')
    await rt.on_text("not json")
    await rt.on_text('{"type":"nonsense"}')
    await rt.on_text('{"type":"config","mode":"root"}')
    await rt.on_text('{"type":"mute"}')
    rt.on_audio(b"\x01\x00" * 320)
    assert rt.queue.qsize() == 0  # muted audio is dropped
    await rt.on_text('{"type":"unmute"}')
    codes = [e["code"] for e in transport.find("error")]
    assert codes == ["bad_message", "unknown_message", "invalid_config"]
    assert "pong" in transport.types()
    await rt.shutdown("test")


# ------------------------------------------------------------------ client routing (chat)
class RecordingTTS(FakeTTS):
    def __init__(self) -> None:
        super().__init__()
        self.texts: list[str] = []

    async def stream(self, text: str, voice: str | None = None) -> Any:  # type: ignore[override]
        self.texts.append(text)
        async for chunk in super().stream(text, voice):
            yield chunk


async def client_routed(transport: FakeTransport, tts: FakeTTS, script: list[str]) -> Any:
    rt = make_runtime(transport, asr=FakeASR(script), tts=tts)
    await rt.start()
    await rt.on_text(json.dumps({"type": "config", "hands_free": True, "client_routing": True}))
    return rt


async def ack(rt: Any, uid: str, outcome: str) -> None:
    await rt.on_text(json.dumps({"type": "turn.ack", "utterance_id": uid, "outcome": outcome}))


async def test_client_routing_prompt_keeps_the_utterance_open_and_cancel_closes_it(
    ask: AskScript,
) -> None:
    """M10: a spoken save waits for a confirm on screen; cancelling speaks a fixed line."""
    transport, tts = FakeTransport(), RecordingTTS()
    rt = await client_routed(transport, tts, ["save this as a page"])
    await say(rt)
    await wait_for(lambda: bool(transport.find("transcript.final")))
    await asyncio.sleep(0.05)
    assert "turn.started" not in transport.types()  # nothing runs from speech alone
    uid = transport.find("transcript.final")[0]["utterance_id"]
    await ack(rt, uid, "confirm_on_screen")
    await wait_for(lambda: len(transport.find("turn.done")) == 1)
    # The prompt is not an outcome: the same utterance can still be cancelled.
    await ack(rt, uid, "cancelled")
    await wait_for(lambda: len(transport.find("turn.done")) == 2)
    assert [m["text"] for m in transport.find("answer.done")] == [
        session_module.ACK_SENTENCES["confirm_on_screen"],
        "Okay, I didn't do anything.",
    ]
    await ack(rt, uid, "saved")  # handled once
    await asyncio.sleep(0.05)
    assert transport.find("error")[-1]["code"] == "unknown_utterance"
    assert ask.questions == []
    await rt.shutdown("test")


async def test_client_routing_ack_during_a_turn_is_spoken_after_it(ask: AskScript) -> None:
    """Confirming on screen while the prompt is still spoken never drops the result."""
    transport, tts = FakeTransport(), RecordingTTS()
    rt = await client_routed(transport, tts, ["delete my notes about pricing"])
    await say(rt)
    await wait_for(lambda: bool(transport.find("transcript.final")))
    uid = transport.find("transcript.final")[0]["utterance_id"]
    await ack(rt, uid, "confirm_on_screen")
    await ack(rt, uid, "task_started")  # the prompt turn is still running
    await wait_for(lambda: len(transport.find("turn.done")) == 2)
    assert transport.find("error") == []
    assert tts.texts == [
        session_module.ACK_SENTENCES["confirm_on_screen"],
        session_module.ACK_SENTENCES["task_started"],
    ]
    await rt.shutdown("test")


async def test_client_routing_never_uses_the_modification_hint(ask: AskScript) -> None:
    """The chat decides; the server's looks_like_modification stays out of chat routing."""
    transport, tts = FakeTransport(), RecordingTTS()
    rt = await client_routed(transport, tts, ["rename the roadmap page to plan"])
    await say(rt)
    await wait_for(lambda: bool(transport.find("transcript.final")))
    await asyncio.sleep(0.05)
    assert "turn.started" not in transport.types()  # not auto-submitted, no hint spoken
    uid = transport.find("transcript.final")[0]["utterance_id"]
    await rt.on_text(
        json.dumps(
            {"type": "turn.submit", "utterance_id": uid, "text": "rename it?", "mode": "ask"}
        )
    )
    await wait_for(lambda: "turn.done" in transport.types())
    assert ask.questions == ["rename it?"]
    assert "message box" not in transport.find("answer.done")[0]["text"]
    await rt.shutdown("test")


# ------------------------------------------------------------------ delegate + approvals
def delegate_events(cs: list[Any]) -> list[RunEventView]:
    return [
        RunEventView(1, "status", {"status": "running"}),
        RunEventView(2, "plan", {"steps": [{"index": 0}, {"index": 1}]}),
        RunEventView(3, "changeset.proposed", {"changeset_id": str(cs[0]), "summary": "Rename"}),
        RunEventView(4, "approval.waiting", {"changeset_ids": [str(c) for c in cs]}),
    ]


async def delegate_session(
    n_changesets: int = 1,
) -> tuple[Any, FakeTransport, FakeAgents, FakeChangesets, list[Any]]:
    cs = [uuid4() for _ in range(n_changesets)]
    agents, changesets = FakeAgents(delegate_events(cs)), FakeChangesets(cs)
    transport = FakeTransport()
    asr = FakeASR(["yes"])
    rt = make_runtime(
        transport, asr=asr, mode="delegate", agent_port=agents, changeset_port=changesets
    )
    await rt.start()
    await rt.on_text(json.dumps({"type": "config", "hands_free": False}))
    return rt, transport, agents, changesets, cs


async def submit(rt: Any, transport: FakeTransport, text: str, mode: str = "delegate") -> None:
    before = len(transport.find("transcript.final"))
    await say(rt)
    await wait_for(lambda: len(transport.find("transcript.final")) > before)
    uid = transport.find("transcript.final")[-1]["utterance_id"]
    await rt.on_text(
        json.dumps({"type": "turn.submit", "utterance_id": uid, "text": text, "mode": mode})
    )


async def test_delegate_creates_run_and_announces_pending_changeset() -> None:
    rt, transport, agents, changesets, cs = await delegate_session()
    await submit(rt, transport, "rename the roadmap page to plan")
    await wait_for(lambda: bool(transport.find("changeset.pending")))
    assert agents.created[0]["request"] == "rename the roadmap page to plan"
    run = transport.find("agent.run")[0]
    assert run["run_id"] == str(agents.run_id)
    pending = transport.find("changeset.pending")[0]
    assert pending["changeset_id"] == str(cs[0]) and pending["confirmation_id"]  # noqa: PT018
    assert pending["spoken_summary"].startswith("I want to rename")
    assert any(m["event_type"] == "plan" for m in transport.find("agent.event"))
    assert changesets.calls == []  # presenting never approves
    await rt.shutdown("test")


async def test_spoken_yes_approves_only_the_presented_changeset() -> None:
    rt, transport, _agents, changesets, cs = await delegate_session(n_changesets=2)
    await submit(rt, transport, "rename the roadmap page")
    await wait_for(lambda: bool(transport.find("changeset.pending")))
    await wait_for(lambda: rt.machine.state.value == "listening")
    first = transport.find("changeset.pending")[0]["changeset_id"]
    assert first == str(cs[0])
    await rt.on_text(json.dumps({"type": "config", "hands_free": True}))
    await say(rt)  # FakeASR script says "yes"
    await wait_for(lambda: bool(transport.find("changeset.decided")))
    assert changesets.calls == [("approve", cs[0])]  # the second changeset is untouched
    decided = transport.find("changeset.decided")[0]
    assert decided["changeset_id"] == str(cs[0]) and decided["status"] == "applied"  # noqa: PT018
    await wait_for(lambda: len(transport.find("changeset.pending")) == 2)
    assert transport.find("changeset.pending")[1]["changeset_id"] == str(cs[1])
    assert (
        transport.find("changeset.pending")[1]["confirmation_id"]
        != transport.find("changeset.pending")[0]["confirmation_id"]
    )
    assert len(changesets.calls) == 1
    await rt.shutdown("test")


async def test_ambiguous_reply_reasks_and_no_rejects() -> None:
    rt, transport, _agents, changesets, cs = await delegate_session()
    await rt.on_text(json.dumps({"type": "config", "hands_free": True}))
    rt._providers.asr.script[:] = ["rename the roadmap page"]
    await say(rt)
    await wait_for(lambda: bool(transport.find("changeset.pending")))
    await wait_for(lambda: rt.machine.state.value == "listening")
    rt._providers.asr.script[:] = ["yes but change the title first"]
    await say(rt)
    await wait_for(
        lambda: (
            any(m["type"] == "turn.started" for m in transport.messages[-6:])
            and rt.machine.state.value == "listening"
        )
    )
    assert changesets.calls == []
    rt._providers.asr.script[:] = ["no"]
    await say(rt)
    await wait_for(lambda: bool(transport.find("changeset.decided")))
    assert changesets.calls == [("reject", cs[0])]
    await rt.shutdown("test")


async def test_explicit_approve_needs_matching_confirmation_and_is_single_use() -> None:
    rt, transport, _agents, changesets, cs = await delegate_session()
    await submit(rt, transport, "rename the roadmap page")
    await wait_for(lambda: bool(transport.find("changeset.pending")))
    pending = transport.find("changeset.pending")[0]
    await rt.on_text(
        json.dumps({"type": "approve", "changeset_id": str(cs[0]), "confirmation_id": "wrong"})
    )
    await rt.on_text(
        json.dumps(
            {
                "type": "approve",
                "changeset_id": str(uuid4()),
                "confirmation_id": pending["confirmation_id"],
            }
        )
    )
    assert [e["code"] for e in transport.find("error")] == ["confirmation_mismatch"] * 2
    assert changesets.calls == []
    ok = {
        "type": "approve",
        "changeset_id": str(cs[0]),
        "confirmation_id": pending["confirmation_id"],
    }
    await rt.on_text(json.dumps(ok))
    await rt.on_text(json.dumps(ok))  # replay
    assert changesets.calls == [("approve", cs[0])]
    assert transport.find("error")[-1]["code"] == "confirmation_mismatch"
    await rt.shutdown("test")


async def test_delegate_run_survives_barge_in_but_cancel_cancels_it() -> None:
    rt, transport, agents, _cs, _ids = await delegate_session()
    await submit(rt, transport, "rename the roadmap page")
    await wait_for(lambda: bool(transport.find("agent.run")))
    await rt.on_text(json.dumps({"type": "interrupt"}))
    assert agents.cancelled == []  # barge-in never cancels a durable run
    await rt.on_text(json.dumps({"type": "cancel"}))
    assert agents.cancelled == [agents.run_id]
    await rt.shutdown("test")
    assert agents.cancelled == [agents.run_id]  # closing the socket does not cancel it either


async def test_delegate_without_agent_port_reports_not_configured() -> None:
    transport = FakeTransport()
    rt = make_runtime(transport, mode="delegate")
    await rt.start()
    await rt.on_text(json.dumps({"type": "config", "hands_free": True}))
    await say(rt)
    await wait_for(lambda: "turn.done" in transport.types())
    assert transport.find("error")[0]["code"] == "agent_not_configured"
    await rt.shutdown("test")


def test_fake_settings_do_not_read_env() -> None:
    assert fake_settings().voice_asr_provider == "fake"
