"""One real-time voice session: audio in, endpointing, ASR, turns, TTS out, barge-in.

Concurrency model (single event loop, one runtime per WebSocket):

* the transport reader calls :meth:`VoiceRuntime.on_text` / :meth:`on_audio`; audio goes into a
  bounded queue (overflow drops the frame and reports ``audio_overflow``),
* ``_audio_loop`` runs the VAD/endpointer and feeds the streaming ASR,
* a *turn* (ask answer, spoken notice) is one task running a body that produces sentences, plus a
  TTS consumer task. Cancelling the turn task cancels both; ``Turn`` objects are the only way JSON
  or audio reaches the client, and they are gated on ``self._turn is turn`` at send time, under
  the send lock, so nothing for an interrupted turn leaves the server after ``turn.interrupted``,
* delegated agent runs are followed by session-level tasks that outlive turns (runs are durable).

Nothing here logs or traces audio, transcripts or tickets: only ids, counts and durations.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID

from opentelemetry import trace
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.ask.events import (
    ConversationEvent,
    DeltaEvent,
    DoneEvent,
    ErrorEvent,
)
from devasya_api.ask.pipeline import AskDeps, run_ask, tenant_transaction
from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError
from devasya_api.db.models import Message
from devasya_api.voice import store
from devasya_api.voice.aio import closing
from devasya_api.voice.framing import MAX_INBOUND_FRAME_BYTES, pack_audio_frame
from devasya_api.voice.phrases import is_cancel_phrase, looks_like_modification, match_decision
from devasya_api.voice.ports import AgentPort, ChangesetPort, RunEventView
from devasya_api.voice.providers.base import ProviderError
from devasya_api.voice.providers.factory import VoiceProviders
from devasya_api.voice.spoken import SentenceChunker, attribution, clean_for_speech, speakable
from devasya_api.voice.telemetry import TurnMetrics, ms_since, now, set_metrics
from devasya_api.voice.tickets import TicketClaims
from devasya_api.voice.vad import Endpointer, SpeechAudio, SpeechEnd, SpeechStart

logger = logging.getLogger("devasya_api.voice")
tracer = trace.get_tracer("devasya_api.voice")

INBOUND_QUEUE_FRAMES = 256  # ~5 s of 20 ms frames
OVERFLOW_REPORT_INTERVAL_S = 1.0
TEXT_MESSAGES_PER_10S = 200
MAX_TURN_TEXT_CHARS = 2000
MAX_STORED_TURN_METRICS = 40
WATCHDOG_TICK_S = 0.5
PACE_LEAD_S = 0.6
VOICE_NAME = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")
ASK_SWITCH_HINT = (
    "That sounds like a request to change your pages. I can't do that by voice yet. Type it "
    "in the message box and I will prepare the change for you to review."
)
# Spoken after the chat itself handled a routed voice turn (``turn.ack``). Fixed sentences:
# the client chooses an outcome, never the words that are spoken.
ACK_SENTENCES = {
    "saved": "Done. I saved that as a page.",
    "task_started": "Okay, I started that task. The changes will appear on screen for review.",
    "failed": "Sorry, I couldn't do that. The reason is on screen.",
    "cancelled": "Okay, I didn't do anything.",
    # A prompt, not an outcome: the utterance stays open for its final ack.
    "confirm_on_screen": "Please check what I heard on screen and confirm it there.",
}
ACK_PROMPTS = frozenset({"confirm_on_screen"})
REASK = "Sorry, I did not catch that. Say approve to apply the change, or reject to discard it."


class Transport(Protocol):
    async def send_text(self, data: str) -> None: ...

    async def send_bytes(self, data: bytes) -> None: ...

    async def close(self, code: int = 1000) -> None: ...


class State(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"


_ALLOWED: dict[State, frozenset[State]] = {
    State.IDLE: frozenset({State.LISTENING}),
    State.LISTENING: frozenset({State.THINKING, State.IDLE}),
    State.THINKING: frozenset({State.SPEAKING, State.LISTENING, State.IDLE}),
    State.SPEAKING: frozenset({State.LISTENING, State.IDLE}),
}


class InvalidTransitionError(Exception):
    pass


class TurnMachine:
    """idle -> listening -> thinking -> speaking -> listening, with strict transitions."""

    def __init__(self) -> None:
        self.state = State.IDLE

    def to(self, new: State) -> None:
        if new == self.state:
            return
        if new not in _ALLOWED[self.state]:
            raise InvalidTransitionError(f"{self.state} -> {new}")
        self.state = new


@dataclass
class Turn:
    id: int
    mode: str
    utterance_id: str
    started: float
    metrics: TurnMetrics = field(default_factory=TurnMetrics)
    task: asyncio.Task[None] | None = None
    tts_requested: float | None = None
    speech_end: float | None = None
    interrupted: bool = False
    seq: int = 0


@dataclass
class PendingApproval:
    changeset_id: UUID
    confirmation_id: str


@dataclass
class SessionConfig:
    hands_free: bool = True
    voice: str | None = None
    mode: str = "ask"
    # True when the client routes every final transcript itself (the chat composer): the
    # server then never auto-submits and never second-guesses the client's choice of mode.
    client_routing: bool = False


TurnBody = Callable[[Turn, "asyncio.Queue[str | None]"], Awaitable[None]]


class VoiceRuntime:
    def __init__(
        self,
        *,
        transport: Transport,
        claims: TicketClaims,
        mode: str,
        conversation_id: UUID | None,
        settings: Settings,
        providers: VoiceProviders,
        session_factory: async_sessionmaker[AsyncSession],
        ask_deps: Callable[[], AskDeps | None],
        agent_port: AgentPort | None = None,
        changeset_port: ChangesetPort | None = None,
        on_closed: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        assert providers.asr is not None and providers.tts is not None  # noqa: PT018, S101
        self._transport = transport
        self.claims = claims
        self.session_id = claims.session_id
        self.user_id = claims.user_id
        self.workspace_id = claims.workspace_id
        self.conversation_id = conversation_id
        self.config = SessionConfig(mode=mode)
        self._settings = settings
        self._providers = providers
        self._factory = session_factory
        self._ask_deps = ask_deps
        self._agents = agent_port
        self._changesets = changeset_port
        self._on_closed = on_closed
        self._asr = providers.asr.create_stream()
        self._tts = providers.tts
        self._endpointer = Endpointer(
            providers.vad.create_stream(),
            threshold=settings.voice_vad_threshold,
            min_speech_ms=settings.voice_min_speech_ms,
            endpoint_silence_ms=settings.voice_endpoint_silence_ms,
            max_utterance_ms=settings.voice_max_utterance_seconds * 1000,
        )
        self.machine = TurnMachine()
        self.idle_timeout_s = float(settings.voice_idle_timeout_seconds)
        self.session_timeout_s = float(settings.voice_session_timeout_seconds)
        self.queue: asyncio.Queue[bytes] = asyncio.Queue(INBOUND_QUEUE_FRAMES)
        self.closed = asyncio.Event()
        self.end_reason: str | None = None
        self.turn_count = 0
        self.dropped_frames = 0

        self._send_lock = asyncio.Lock()
        self._turn: Turn | None = None
        self._next_turn_id = 1
        self._utterance_seq = 0
        self._utterance_id: str | None = None
        self._utterance_started = 0.0
        self._first_partial_ms: float | None = None
        self._asr_span: trace.Span | None = None
        self._finals: OrderedDict[str, str] = OrderedDict()
        self._submitted: set[str] = set()
        self._muted = False
        self._closing = False
        self._last_activity = now()
        self._started = now()
        self._last_overflow_report = 0.0
        self._text_times: deque[float] = deque()
        self._tasks: set[asyncio.Task[Any]] = set()
        self._audio_task: asyncio.Task[None] | None = None
        self._watchdog_task: asyncio.Task[None] | None = None
        self._followers: dict[UUID, asyncio.Task[None]] = {}
        self._notices: deque[str] = deque()
        self._pending: PendingApproval | None = None
        self._pending_ids: deque[UUID] = deque()
        self._known_changesets: set[UUID] = set()
        self._span: trace.Span | None = None
        self._turn_metrics: list[dict[str, float]] = []
        self._barge_ins = 0
        self._failed = False
        self.pace_lead_s = PACE_LEAD_S
        self._pending_timing: tuple[str, float, float, float | None] | None = None
        self.last_turn_metrics: TurnMetrics | None = None
        self.token_exp = claims.token_exp

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        self._span = tracer.start_span("voice.session")
        self._span.set_attribute("voice.session_id", str(self.session_id))
        self._span.set_attribute("voice.mode", self.config.mode)
        self.machine.to(State.LISTENING)
        self._sync_vad()
        self._audio_task = asyncio.create_task(self._audio_loop(), name="voice-audio")
        self._watchdog_task = asyncio.create_task(self._watchdog(), name="voice-watchdog")
        sample_rate = self._tts.sample_rate
        await self._send_json(
            {
                "type": "ready",
                "session_id": str(self.session_id),
                "audio_out": {
                    "encoding": "pcm_s16le",
                    "sample_rate": sample_rate,
                    "channels": 1,
                },
            }
        )

    async def shutdown(self, reason: str, *, failed: bool = False) -> None:
        """Idempotent. Releases every provider resource on every exit path."""
        if self._closing:
            return
        self._closing = True
        self.end_reason = reason
        self._failed = failed
        current = asyncio.current_task()
        turn, self._turn = self._turn, None
        if turn is not None:
            turn.interrupted = True
        tasks: list[asyncio.Task[Any]] = []
        if turn is not None and turn.task is not None:
            tasks.append(turn.task)
        tasks += list(self._followers.values())
        tasks += [t for t in (self._audio_task, self._watchdog_task) if t is not None]
        tasks += list(self._tasks)
        waiting = [t for t in tasks if t is not current and not t.done()]
        for task in waiting:
            task.cancel()
        if waiting:
            await asyncio.gather(*waiting, return_exceptions=True)
        with suppress(Exception):
            await self._asr.close()
        if self._asr_span is not None:
            self._asr_span.end()
            self._asr_span = None
        self.machine.state = State.IDLE
        with suppress(Exception):
            await self._send_json({"type": "session.ended", "reason": reason}, force=True)
        with suppress(Exception):
            await self._transport.close(1000)
        await self._persist_end()
        if self._span is not None:
            self._span.set_attribute("voice.turns", self.turn_count)
            self._span.set_attribute("voice.end_reason", reason)
            self._span.set_attribute("voice.barge_ins", self._barge_ins)
            self._span.end()
        if self._on_closed is not None:
            with suppress(Exception):
                await self._on_closed()
        self.closed.set()

    async def revoke(self, reason: str) -> None:
        """The speaker lost access to the workspace: say so, then end the session."""
        if self._closing:
            return
        with suppress(Exception):
            await self.send_error("access_revoked", "You no longer have access to this workspace.")
        await self.shutdown(reason)

    async def _persist_end(self) -> None:
        metrics: dict[str, Any] = {
            "turns": self._turn_metrics[-MAX_STORED_TURN_METRICS:],
            "barge_ins": self._barge_ins,
            "dropped_frames": self.dropped_frames,
        }
        try:
            await store.finish_row(
                self._factory,
                session_id=self.session_id,
                user_id=self.user_id,
                reason=re.sub(r"[^a-z0-9_]", "_", self.end_reason or "closed")[:60],
                turns=self.turn_count,
                metrics=metrics,
                failed=self._failed,
                conversation_id=self.conversation_id,
            )
        except Exception as exc:  # noqa: BLE001 - never log exc_info (statement parameters)
            logger.error("voice session persist failed", extra={"error_type": type(exc).__name__})  # noqa: TRY400

    def _spawn(self, coro: Awaitable[None], name: str) -> asyncio.Task[None]:
        task = asyncio.ensure_future(coro)
        task.set_name(name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # ------------------------------------------------------------------ sending

    async def _send_json(self, message: dict[str, Any], *, force: bool = True) -> None:
        async with self._send_lock:
            await self._transport.send_text(json.dumps(message, separators=(",", ":")))

    async def _emit(self, turn: Turn, message: dict[str, Any]) -> bool:
        """Send ``message`` only while ``turn`` is the current, uninterrupted turn."""
        async with self._send_lock:
            if self._turn is not turn or turn.interrupted:
                return False
            await self._transport.send_text(json.dumps(message, separators=(",", ":")))
            return True

    async def _emit_audio(self, turn: Turn, pcm: bytes) -> bool:
        async with self._send_lock:
            if self._turn is not turn or turn.interrupted:
                return False
            frame = pack_audio_frame(turn.id, turn.seq, pcm)
            turn.seq += 1
            await self._transport.send_bytes(frame)
            return True

    async def send_error(self, code: str, message: str, *, retryable: bool = False) -> None:
        with suppress(Exception):
            await self._send_json(
                {"type": "error", "code": code, "message": message, "retryable": retryable}
            )

    # ------------------------------------------------------------------ inbound

    def _touch(self) -> None:
        self._last_activity = now()

    def on_audio(self, frame: bytes) -> None:
        if self._closing:
            return
        if len(frame) > MAX_INBOUND_FRAME_BYTES:
            self._spawn(self.send_error("frame_too_large", "Audio frame is too large."), "err")
            return
        if self._muted or not frame:
            return
        try:
            self.queue.put_nowait(frame)
        except asyncio.QueueFull:
            self.dropped_frames += 1
            moment = now()
            if moment - self._last_overflow_report >= OVERFLOW_REPORT_INTERVAL_S:
                self._last_overflow_report = moment
                self._spawn(
                    self.send_error(
                        "audio_overflow",
                        "Audio is arriving faster than it can be processed.",
                        retryable=True,
                    ),
                    "overflow",
                )

    async def on_text(self, raw: str) -> None:
        if self._closing:
            return
        moment = now()
        self._text_times.append(moment)
        while self._text_times and moment - self._text_times[0] > 10:
            self._text_times.popleft()
        if len(self._text_times) > TEXT_MESSAGES_PER_10S:
            await self.send_error("rate_limited", "Too many messages.", retryable=True)
            return
        try:
            message = json.loads(raw)
        except ValueError:
            await self.send_error("bad_message", "Messages must be JSON.")
            return
        if not isinstance(message, dict) or not isinstance(message.get("type"), str):
            await self.send_error("bad_message", "Messages need a type.")
            return
        self._touch()
        kind: str = message["type"]
        handlers: dict[str, Callable[[dict[str, Any]], Awaitable[None]]] = {
            "config": self._on_config,
            "turn.submit": self._on_submit,
            "turn.ack": self._on_ack,
            "approve": self._on_approve,
            "reject": self._on_reject,
            "cancel": self._on_cancel,
            "interrupt": self._on_interrupt,
        }
        if kind == "ping":
            await self._send_json({"type": "pong"})
        elif kind == "mute":
            await self._set_muted(True)
        elif kind == "unmute":
            await self._set_muted(False)
        elif kind == "end":
            await self.shutdown("client_end")
        elif kind in handlers:
            await handlers[kind](message)
        else:
            await self.send_error("unknown_message", "Unknown message type.")

    async def _on_config(self, message: dict[str, Any]) -> None:
        hands_free = message.get("hands_free", self.config.hands_free)
        voice = message.get("voice", self.config.voice)
        mode = message.get("mode", self.config.mode)
        client_routing = message.get("client_routing", self.config.client_routing)
        if (
            not isinstance(hands_free, bool)
            or not isinstance(client_routing, bool)
            or mode not in ("ask", "delegate")
            or (voice is not None and not (isinstance(voice, str) and VOICE_NAME.match(voice)))
        ):
            await self.send_error("invalid_config", "Invalid configuration.")
            return
        self.config = SessionConfig(hands_free, voice, mode, client_routing)

    async def _set_muted(self, muted: bool) -> None:
        self._muted = muted
        if muted:
            await self._drop_utterance()

    async def _drop_utterance(self) -> None:
        self._drain_queue()
        self._endpointer.reset()
        if self._utterance_id is not None:
            self._utterance_id = None
            with suppress(Exception):
                await self._asr.cancel()
            if self._asr_span is not None:
                self._asr_span.end()
                self._asr_span = None

    def _drain_queue(self) -> None:
        while not self.queue.empty():
            self.queue.get_nowait()

    async def _on_submit(self, message: dict[str, Any]) -> None:
        utterance_id = message.get("utterance_id")
        submitted = message.get("text")
        mode = message.get("mode", self.config.mode)
        if (
            not isinstance(utterance_id, str)
            or not isinstance(submitted, str)
            or mode not in ("ask", "delegate")
        ):
            await self.send_error("invalid_submit", "turn.submit needs utterance_id, text, mode.")
            return
        if utterance_id not in self._finals or utterance_id in self._submitted:
            await self.send_error("unknown_utterance", "That utterance cannot be submitted.")
            return
        body = submitted.strip()[:MAX_TURN_TEXT_CHARS]
        if not body:
            await self.send_error("empty_utterance", "Nothing to submit.")
            return
        await self._handle_utterance(utterance_id, body, mode)

    async def _on_ack(self, message: dict[str, Any]) -> None:
        """The chat handled a final transcript itself (saved a page, started a task)."""
        utterance_id = message.get("utterance_id")
        outcome = message.get("outcome")
        if not isinstance(utterance_id, str) or outcome not in ACK_SENTENCES:
            await self.send_error("invalid_ack", "turn.ack needs utterance_id and outcome.")
            return
        if utterance_id not in self._finals or utterance_id in self._submitted:
            await self.send_error("unknown_utterance", "That utterance cannot be acknowledged.")
            return
        if outcome not in ACK_PROMPTS:
            self._submitted.add(utterance_id)
        sentence = ACK_SENTENCES[outcome]
        if self._turn is not None or self.machine.state is not State.LISTENING:
            # The user confirmed on screen while something is still being said: speak the
            # sentence right after it instead of dropping it.
            self._notice(sentence)
            return
        self._begin_turn("ask", utterance_id, self._speak_body(sentence, hint=True))

    async def _on_interrupt(self, message: dict[str, Any]) -> None:
        await self._interrupt("client", now())

    async def _on_cancel(self, message: dict[str, Any]) -> None:
        t0 = now()
        await self._cancel_runs()
        await self._interrupt("cancelled", t0)

    async def _on_approve(self, message: dict[str, Any]) -> None:
        await self._explicit_decision("approve", message)

    async def _on_reject(self, message: dict[str, Any]) -> None:
        await self._explicit_decision("reject", message)

    async def _explicit_decision(self, action: str, message: dict[str, Any]) -> None:
        pending = self._pending
        changeset_id, confirmation = message.get("changeset_id"), message.get("confirmation_id")
        if (
            pending is None
            or not isinstance(changeset_id, str)
            or not isinstance(confirmation, str)
            or str(pending.changeset_id) != changeset_id
            or not secrets.compare_digest(pending.confirmation_id, confirmation)
        ):
            await self.send_error("confirmation_mismatch", "No matching pending approval.")
            return
        await self._decide(action)

    # ------------------------------------------------------------------ audio / VAD / ASR

    def _sync_vad(self) -> None:
        """Barge-in uses its own (usually equal) minimum speech duration while a turn runs."""
        active = self._turn is not None
        self._endpointer.min_speech_ms = (
            self._settings.voice_barge_in_min_speech_ms
            if active
            else self._settings.voice_min_speech_ms
        )

    async def _audio_loop(self) -> None:
        while True:
            frame = await self.queue.get()
            try:
                for event in self._endpointer.feed(frame):
                    if isinstance(event, SpeechStart):
                        await self._on_speech_start(event)
                    elif isinstance(event, SpeechAudio):
                        if self._utterance_id is not None:
                            await self._asr.push(event.audio)
                    elif isinstance(event, SpeechEnd):
                        await self._on_speech_end()
            except ProviderError as exc:
                await self._asr_failed(exc)
            except Exception as exc:  # noqa: BLE001
                logger.error("voice audio loop error", extra={"error_type": type(exc).__name__})  # noqa: TRY400
                await self._asr_failed(ProviderError("asr_failed"))

    async def _asr_failed(self, exc: ProviderError) -> None:
        self._utterance_id = None
        self._endpointer.reset()
        with suppress(Exception):
            await self._asr.cancel()
        await self.send_error(exc.code, "Speech recognition failed.", retryable=exc.retryable)

    async def _on_speech_start(self, event: SpeechStart) -> None:
        detected = now()
        self._touch()
        if self._turn is not None:
            await self._interrupt("barge_in", detected)
        await self._send_json({"type": "vad", "state": "speech_start"})
        self._utterance_seq += 1
        self._utterance_id = f"u{self._utterance_seq}"
        self._utterance_started = detected
        self._first_partial_ms = None
        self._asr_span = tracer.start_span("voice.asr")
        self._asr_span.set_attribute("voice.utterance_seq", self._utterance_seq)
        await self._asr.start_utterance(self._utterance_id, self._on_partial)
        await self._asr.push(event.audio)

    async def _on_partial(self, partial: str) -> None:
        uid = self._utterance_id
        if uid is None or self._closing:
            return
        if self._first_partial_ms is None:
            self._first_partial_ms = ms_since(self._utterance_started)
            if self._asr_span is not None:
                self._asr_span.set_attribute("asr.first_partial_ms", self._first_partial_ms)
        await self._send_json({"type": "transcript.partial", "utterance_id": uid, "text": partial})

    async def _on_speech_end(self) -> None:
        uid = self._utterance_id
        if uid is None:
            return
        ended = now()
        await self._send_json({"type": "vad", "state": "speech_end"})
        try:
            final = await self._asr.finalize()
        finally:
            self._utterance_id = None
        endpoint_ms = ms_since(ended)
        if self._asr_span is not None:
            self._asr_span.set_attribute("asr.endpoint_ms", endpoint_ms)
            self._asr_span.end()
            self._asr_span = None
        text_final = final.strip()
        await self._send_json({"type": "transcript.final", "utterance_id": uid, "text": text_final})
        if not text_final:
            return
        self._finals[uid] = text_final
        while len(self._finals) > 16:
            self._finals.popitem(last=False)
        self._touch()
        self._pending_timing = (uid, ended, endpoint_ms, self._first_partial_ms)
        if self.config.hands_free and not self.config.client_routing:
            await self._handle_utterance(uid, text_final[:MAX_TURN_TEXT_CHARS], self.config.mode)

    # ------------------------------------------------------------------ turns

    async def _handle_utterance(self, utterance_id: str, text_: str, mode: str) -> None:
        if utterance_id in self._submitted:
            return
        self._submitted.add(utterance_id)
        if self._pending is not None:
            decision = match_decision(text_)
            if decision == "ambiguous":
                self._notice(REASK)
                return
            await self._decide(decision)
            return
        if self._followers and is_cancel_phrase(text_):
            await self._cancel_runs()
            self._notice("Okay, I cancelled the run.")
            return
        if self._turn is not None:
            await self.send_error("turn_in_progress", "A turn is already running.", retryable=True)
            return
        body: TurnBody
        if mode == "delegate":
            body = self._delegate_body(text_)
        elif not self.config.client_routing and looks_like_modification(text_):
            body = self._speak_body(ASK_SWITCH_HINT, hint=True)
        else:
            body = self._ask_body(text_)
        self._begin_turn(mode, utterance_id, body)

    def _begin_turn(self, mode: str, utterance_id: str, body: TurnBody) -> Turn:
        turn = Turn(self._next_turn_id, mode, utterance_id, now())
        self._next_turn_id += 1
        self.turn_count += 1
        timing = self._pending_timing
        if timing is not None and timing[0] == utterance_id:
            turn.speech_end = timing[1]
            turn.metrics.asr_endpoint_ms = timing[2]
            turn.metrics.asr_first_partial_ms = timing[3]
        self._turn = turn
        self.machine.to(State.THINKING)
        self._sync_vad()
        turn.task = asyncio.create_task(self._turn_main(turn, body), name=f"voice-turn-{turn.id}")
        return turn

    async def _turn_main(self, turn: Turn, body: TurnBody) -> None:
        span = tracer.start_span("voice.turn")
        span.set_attribute("voice.turn_id", turn.id)
        span.set_attribute("voice.mode", turn.mode)
        queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=16)
        outcome = "completed"
        tts_task: asyncio.Task[None] | None = None
        body_task: asyncio.Task[None] | None = None
        try:
            await self._emit(
                turn,
                {
                    "type": "turn.started",
                    "turn_id": turn.id,
                    "mode": turn.mode,
                    "utterance_id": turn.utterance_id,
                },
            )
            tts_task = asyncio.create_task(self._tts_consumer(turn, queue), name="voice-tts")
            body_task = asyncio.ensure_future(body(turn, queue))
            done, _ = await asyncio.wait({body_task, tts_task}, return_when=asyncio.FIRST_COMPLETED)
            if tts_task in done and body_task not in done:
                body_task.cancel()
                await asyncio.gather(body_task, return_exceptions=True)
                await tts_task  # raises the TTS error
            await body_task
            await queue.put(None)
            await tts_task
            await self._emit(turn, {"type": "turn.done", "turn_id": turn.id})
        except asyncio.CancelledError:
            outcome = "interrupted"
            raise
        except ProviderError as exc:
            outcome = "failed"
            await self._emit(
                turn,
                {
                    "type": "error",
                    "code": exc.code,
                    "message": "Voice provider failed.",
                    "retryable": exc.retryable,
                },
            )
            await self._emit(turn, {"type": "turn.done", "turn_id": turn.id})
        except Exception as exc:  # noqa: BLE001
            outcome = "failed"
            logger.error("voice turn failed", extra={"error_type": type(exc).__name__})  # noqa: TRY400
            await self._emit(
                turn,
                {
                    "type": "error",
                    "code": "internal_error",
                    "message": "An internal error occurred.",
                    "retryable": True,
                },
            )
            await self._emit(turn, {"type": "turn.done", "turn_id": turn.id})
        finally:
            pending = [t for t in (body_task, tts_task) if t is not None]
            for task in pending:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            turn.metrics.turn_total_ms = ms_since(turn.started)
            set_metrics(span, turn.metrics)
            span.set_attribute("voice.outcome", outcome)
            span.end()
            self._record_metrics(turn)
            if self._turn is turn:
                self._turn = None
                if not self._closing:
                    self.machine.to(State.LISTENING)
                    self._sync_vad()
                    self._kick_notices()

    def _record_metrics(self, turn: Turn) -> None:
        self._turn_metrics.append(turn.metrics.as_attributes())
        self.last_turn_metrics = turn.metrics

    async def _interrupt(self, reason: str, t0: float) -> None:
        turn = self._turn
        if turn is None:
            return
        turn.interrupted = True
        self._turn = None
        self.machine.to(State.LISTENING)
        self._sync_vad()
        self._barge_ins += 1
        await self._send_json({"type": "turn.interrupted", "turn_id": turn.id, "reason": reason})
        turn.metrics.barge_in_stop_ms = ms_since(t0)
        if turn.task is not None:
            turn.task.cancel()
            await asyncio.gather(turn.task, return_exceptions=True)
        self._kick_notices()

    async def _tts_consumer(self, turn: Turn, queue: asyncio.Queue[str | None]) -> None:
        started = False
        sent_s = 0.0
        clock0 = 0.0
        span: trace.Span | None = None
        try:
            while True:
                sentence = await queue.get()
                if sentence is None:
                    break
                if turn.tts_requested is None:
                    turn.tts_requested = now()
                    span = tracer.start_span("voice.tts")
                async with closing(self._tts.stream(sentence, self.config.voice)) as chunks:
                    async for pcm in chunks:
                        if not started:
                            started = True
                            if self._turn is turn:
                                self.machine.to(State.SPEAKING)
                            turn.metrics.tts_first_audio_ms = ms_since(turn.tts_requested)
                            if turn.speech_end is not None:
                                turn.metrics.extra["endpoint_to_first_audio_ms"] = ms_since(
                                    turn.speech_end
                                )
                            await self._emit(turn, {"type": "tts.start", "turn_id": turn.id})
                        # Pace to real time (bounded lead) so a barge-in finds the turn still
                        # speaking and the client never buffers more than ``pace_lead_s``.
                        lead = sent_s - (now() - clock0)
                        if lead < 0:
                            clock0, lead = now() - sent_s, 0.0
                        if lead > self.pace_lead_s:
                            await asyncio.sleep(lead - self.pace_lead_s)
                        if not await self._emit_audio(turn, pcm):
                            return
                        if sent_s == 0.0:
                            clock0 = now()
                        sent_s += len(pcm) / 2 / self._tts.sample_rate
            if started:
                await self._emit(turn, {"type": "tts.end", "turn_id": turn.id})
        finally:
            if span is not None:
                if turn.metrics.tts_first_audio_ms is not None:
                    span.set_attribute("tts.first_audio_ms", turn.metrics.tts_first_audio_ms)
                span.end()

    # ---- turn bodies

    def _speak_body(self, sentence: str, *, hint: bool = False) -> TurnBody:
        async def body(turn: Turn, queue: asyncio.Queue[str | None]) -> None:
            if hint:
                await self._emit(
                    turn,
                    {
                        "type": "answer.done",
                        "turn_id": turn.id,
                        "message_id": None,
                        "conversation_id": str(self.conversation_id)
                        if self.conversation_id
                        else None,
                        "text": sentence,
                        "citations": [],
                    },
                )
            await queue.put(sentence)

        return body

    def _notice(self, spoken: str) -> None:
        self._notices.append(spoken)
        self._kick_notices()

    def _kick_notices(self) -> None:
        if self._closing or self._turn is not None or not self._notices:
            return
        if self.machine.state is not State.LISTENING:
            return
        sentences = list(self._notices)
        self._notices.clear()

        async def body(turn: Turn, queue: asyncio.Queue[str | None]) -> None:
            for sentence in sentences:
                await queue.put(sentence)

        self._begin_turn("delegate", "", body)

    def _ask_body(self, question: str) -> TurnBody:
        async def body(turn: Turn, queue: asyncio.Queue[str | None]) -> None:
            deps = self._ask_deps()
            if deps is None:
                await self._emit(
                    turn,
                    {
                        "type": "error",
                        "code": "llm_not_configured",
                        "message": "The assistant is not configured.",
                        "retryable": False,
                    },
                )
                await queue.put("Sorry, the assistant is not available right now.")
                return
            chunker = SentenceChunker()
            started = now()
            spoken = False
            titles: list[str] = []
            message_ids: list[UUID] = []
            events = run_ask(
                deps,
                user_id=self.user_id,
                workspace_id=self.workspace_id,
                conversation_id=self.conversation_id,
                question=question,
                stream=True,
            )
            try:
                async with closing(events):
                    async for event in events:
                        if isinstance(event, ConversationEvent):
                            self.conversation_id = event.conversation_id
                            message_ids = [event.user_message_id, event.assistant_message_id]
                        elif isinstance(event, DeltaEvent):
                            if turn.metrics.llm_ttft_ms is None:
                                turn.metrics.llm_ttft_ms = ms_since(started)
                            await self._emit(
                                turn,
                                {"type": "answer.delta", "turn_id": turn.id, "text": event.text},
                            )
                            for sentence in chunker.feed(event.text):
                                spoken = True
                                await queue.put(sentence)
                        elif isinstance(event, DoneEvent):
                            message = event.message
                            titles = [c.page_title for c in message.citations]
                            if turn.metrics.llm_ttft_ms is None:
                                turn.metrics.llm_ttft_ms = ms_since(started)
                            tail = chunker.flush()
                            if not spoken and not tail:
                                tail = speakable(message.content)
                            for sentence in tail:
                                spoken = True
                                await queue.put(sentence)
                            await self._emit(
                                turn,
                                {
                                    "type": "answer.done",
                                    "turn_id": turn.id,
                                    "message_id": str(message.id),
                                    "conversation_id": str(self.conversation_id),
                                    "text": message.content,
                                    "citations": [
                                        c.model_dump(mode="json") for c in message.citations
                                    ],
                                },
                            )
                            line = attribution(titles)
                            if line and message.status == "completed":
                                await queue.put(line)
                        elif isinstance(event, ErrorEvent):
                            await self._emit(
                                turn,
                                {
                                    "type": "error",
                                    "code": event.code,
                                    "message": event.message,
                                    "retryable": event.status_code >= 500,
                                },
                            )
                            await queue.put("Sorry, I could not answer that.")
            finally:
                if message_ids:
                    await self._mark_voice(message_ids)

        return body

    async def _mark_voice(self, message_ids: list[UUID]) -> None:
        """Set ``metadata.source = "voice"`` after the pipeline settled the messages."""
        try:
            async with tenant_transaction(self._factory, self.user_id) as session:
                await session.execute(
                    update(Message)
                    .where(Message.id.in_(message_ids), Message.workspace_id == self.workspace_id)
                    .values(
                        metadata_=Message.metadata_.op("||")(
                            text("""'{"source":"voice"}'::jsonb""")
                        )
                    )
                )
        except Exception as exc:  # noqa: BLE001
            logger.error("voice message tagging failed", extra={"error_type": type(exc).__name__})  # noqa: TRY400

    # ---- delegate

    def _delegate_body(self, request: str) -> TurnBody:
        async def body(turn: Turn, queue: asyncio.Queue[str | None]) -> None:
            if self._agents is None:
                await self._emit(
                    turn,
                    {
                        "type": "error",
                        "code": "agent_not_configured",
                        "message": "Agents are not available.",
                        "retryable": False,
                    },
                )
                await queue.put("Sorry, delegation is not available right now.")
                return
            try:
                run = await self._agents.create_run(
                    user_id=self.user_id,
                    workspace_id=self.workspace_id,
                    request=request,
                    conversation_id=self.conversation_id,
                )
            except AppError as exc:
                await self._emit(
                    turn,
                    {
                        "type": "error",
                        "code": exc.code,
                        "message": exc.message,
                        "retryable": exc.status_code == 429,
                    },
                )
                await queue.put("Sorry, I could not start that task.")
                return
            await self._emit(
                turn,
                {
                    "type": "agent.run",
                    "turn_id": turn.id,
                    "run_id": str(run.run_id),
                    "status": run.status,
                },
            )
            self._followers[run.run_id] = asyncio.create_task(
                self._follow_run(run.run_id), name="voice-run-follower"
            )
            await queue.put("Okay, I am working on it. I will tell you what I find.")

        return body

    async def _follow_run(self, run_id: UUID) -> None:
        assert self._agents is not None  # noqa: S101
        try:
            async with closing(
                self._agents.events(
                    user_id=self.user_id, workspace_id=self.workspace_id, run_id=run_id
                )
            ) as events:
                async for event in events:
                    await self._on_run_event(run_id, event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("voice run follower failed", extra={"error_type": type(exc).__name__})  # noqa: TRY400
            await self.send_error(
                "agent_stream_failed", "Lost the agent event stream.", retryable=True
            )
        finally:
            self._followers.pop(run_id, None)

    async def _on_run_event(self, run_id: UUID, event: RunEventView) -> None:
        await self._send_json(
            {
                "type": "agent.event",
                "run_id": str(run_id),
                "event_type": event.type,
                "payload": event.payload,
            }
        )
        payload = event.payload
        if event.type == "plan":
            steps = payload.get("steps")
            if isinstance(steps, list) and steps:
                self._notice(f"I made a plan with {len(steps)} steps.")
        elif event.type == "approval.waiting":
            ids = payload.get("changeset_ids")
            for raw in ids if isinstance(ids, list) else []:
                with suppress(ValueError, TypeError):
                    cid = UUID(str(raw))
                    if cid not in self._known_changesets:
                        self._known_changesets.add(cid)
                        self._pending_ids.append(cid)
            await self._present_next()
        elif event.type == "approval.resolved":
            await self._on_resolved_elsewhere(payload)
        elif event.type == "summary":
            summary = clean_for_speech(str(payload.get("text", "")))
            if summary:
                self._notice(summary[:400])
        elif event.type == "error":
            self._notice("The task ran into a problem and stopped.")
        elif event.type == "cancelled":
            self._notice("The task was cancelled.")
        elif event.type == "limit.reached":
            self._notice("The task hit a limit and stopped.")

    async def _on_resolved_elsewhere(self, payload: dict[str, Any]) -> None:
        raw = payload.get("changeset_id")
        status = payload.get("status")
        if not isinstance(raw, str) or not isinstance(status, str):
            return
        if self._pending is not None and str(self._pending.changeset_id) == raw:
            self._pending = None
            await self._send_json(
                {"type": "changeset.decided", "changeset_id": raw, "status": status}
            )
            await self._present_next()

    async def _present_next(self) -> None:
        if self._changesets is None:
            return
        while self._pending is None and self._pending_ids:
            changeset_id = self._pending_ids.popleft()
            brief = await self._changesets.brief(
                user_id=self.user_id, workspace_id=self.workspace_id, changeset_id=changeset_id
            )
            if brief is None or brief.status != "awaiting_approval":
                continue
            self._pending = PendingApproval(changeset_id, secrets.token_urlsafe(16))
            await self._send_json(
                {
                    "type": "changeset.pending",
                    "changeset_id": str(changeset_id),
                    "summary": brief.summary,
                    "spoken_summary": brief.spoken_summary,
                    "confirmation_id": self._pending.confirmation_id,
                }
            )
            self._notice(
                f"{brief.spoken_summary} Say approve to apply it, or reject to discard it."
            )

    async def _decide(self, action: str) -> None:
        pending, self._pending = self._pending, None  # single use
        if pending is None or self._changesets is None:
            return
        try:
            if action == "approve":
                status = await self._changesets.approve(
                    user_id=self.user_id,
                    workspace_id=self.workspace_id,
                    changeset_id=pending.changeset_id,
                )
            else:
                status = await self._changesets.reject(
                    user_id=self.user_id,
                    workspace_id=self.workspace_id,
                    changeset_id=pending.changeset_id,
                )
        except AppError as exc:
            await self.send_error(exc.code, "The change could not be decided.")
            self._notice("Sorry, I could not do that.")
            await self._present_next()
            return
        await self._send_json(
            {
                "type": "changeset.decided",
                "changeset_id": str(pending.changeset_id),
                "status": status,
            }
        )
        spoken = {
            "applied": "Done. The change was applied.",
            "rejected": "Okay, I discarded the change.",
            "conflicted": "The page changed in the meantime, so I could not apply it.",
            "failed": "I could not apply the change.",
        }.get(status, "Okay.")
        self._notice(spoken)
        await self._present_next()

    async def _cancel_runs(self) -> None:
        if self._agents is None:
            return
        for run_id in list(self._followers):
            with suppress(Exception):
                await self._agents.cancel(
                    user_id=self.user_id, workspace_id=self.workspace_id, run_id=run_id
                )

    # ------------------------------------------------------------------ watchdog

    async def _watchdog(self) -> None:
        while True:
            await asyncio.sleep(WATCHDOG_TICK_S)
            moment = now()
            reason: str | None = None
            if self.token_exp is not None and time.time() >= self.token_exp:
                reason = "token_expired"
            elif moment - self._started >= self.session_timeout_s:
                reason = "session_timeout"
            elif moment - self._last_activity >= self.idle_timeout_s:
                reason = "idle_timeout"
            if reason is not None:
                await self.shutdown(reason)
                return
