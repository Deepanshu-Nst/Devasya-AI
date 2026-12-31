"""In-process harness for ``VoiceRuntime`` unit tests (FAKE providers, fake transport)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from devasya_api.ask.events import ConversationEvent, DeltaEvent, DoneEvent
from devasya_api.core.config import Settings
from devasya_api.domain.ask import Citation, Message
from devasya_api.voice.framing import unpack_audio_frame
from devasya_api.voice.ports import ChangesetBrief, RunEventView, RunRef
from devasya_api.voice.providers.factory import VoiceProviders
from devasya_api.voice.providers.fake import FakeASR, FakeTTS, FakeVAD
from devasya_api.voice.session import VoiceRuntime
from devasya_api.voice.tickets import TicketClaims

from .voice_support import frames, silence_pcm, speech_pcm


class FakeTransport:
    """Records everything the server sends, in order."""

    def __init__(self) -> None:
        self.log: list[tuple[str, Any]] = []
        self.closed = False

    async def send_text(self, data: str) -> None:
        self.log.append(("text", json.loads(data)))

    async def send_bytes(self, data: bytes) -> None:
        self.log.append(("bytes", data))

    async def close(self, code: int = 1000) -> None:
        self.closed = True

    @property
    def messages(self) -> list[dict[str, Any]]:
        return [p for k, p in self.log if k == "text"]

    def types(self) -> list[str]:
        return [m["type"] for m in self.messages]

    def audio(self) -> list[tuple[int, int, bytes]]:
        return [unpack_audio_frame(p) for k, p in self.log if k == "bytes"]

    def find(self, kind: str) -> list[dict[str, Any]]:
        return [m for m in self.messages if m["type"] == kind]


async def wait_for(condition: Callable[[], bool], timeout: float = 5.0) -> None:  # noqa: ASYNC109
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


def fake_settings(**overrides: Any) -> Settings:
    base = Settings(
        _env_file=None,
        app_env="test",
        voice_asr_provider="fake",
        voice_tts_provider="fake",
    )
    return base.model_copy(update=overrides)


def fake_message(
    text: str, status: str = "completed", titles: tuple[str, ...] = ("Roadmap",)
) -> Message:
    cites = [
        Citation(
            ref=f"S{i + 1}",
            ordinal=i + 1,
            page_id=uuid4(),
            block_id=None,
            source_block_id=None,
            source_revision=1,
            page_title=t,
            heading_path=[],
            excerpt="",
            route="/x",
            available=True,
        )
        for i, t in enumerate(titles)
    ]
    return Message(
        id=uuid4(),
        role="assistant",
        content=text,
        status=status,
        error_code=None,
        created_at=datetime.now(UTC),
        completed_at=None,
        citations=cites,
        metadata={},
    )


@dataclass
class AskScript:
    """Controls the stubbed ``run_ask``: ``cite`` finishes, ``hold`` blocks after one delta."""

    mode: str = "cite"
    questions: list[str] = field(default_factory=list)
    cancelled: int = 0
    answer: str = "Fusion merges the rankings [S1]. It scores by rank position.\nConfidence: high"

    def factory(self) -> Any:
        script = self

        async def run_ask(deps: Any, **kwargs: Any) -> AsyncIterator[Any]:
            script.questions.append(kwargs["question"])
            conv = kwargs["conversation_id"] or uuid4()
            yield ConversationEvent(conv, uuid4(), uuid4())
            try:
                if script.mode == "hold":
                    yield DeltaEvent("Partial answer without a boundary ")
                    await asyncio.Event().wait()
                for piece in script.answer.split(" "):
                    yield DeltaEvent(piece + " ")
                    await asyncio.sleep(0)
                yield DoneEvent(fake_message(script.answer.split("\nConfidence")[0]))
            except asyncio.CancelledError:
                script.cancelled += 1
                raise

        return run_ask


class FakeAgents:
    def __init__(self, events: list[RunEventView] | None = None) -> None:
        self.created: list[dict[str, Any]] = []
        self.cancelled: list[UUID] = []
        self.script = events or []
        self.release = asyncio.Event()
        self.run_id = uuid4()

    async def create_run(
        self, *, user_id: UUID, workspace_id: UUID, request: str, conversation_id: UUID | None
    ) -> RunRef:
        self.created.append({"user_id": user_id, "request": request})
        return RunRef(self.run_id, "queued")

    async def events(
        self, *, user_id: UUID, workspace_id: UUID, run_id: UUID
    ) -> AsyncIterator[RunEventView]:
        for event in self.script:
            yield event
        await self.release.wait()

    async def cancel(self, *, user_id: UUID, workspace_id: UUID, run_id: UUID) -> None:
        self.cancelled.append(run_id)


class FakeChangesets:
    def __init__(self, ids: list[UUID]) -> None:
        self.ids = ids
        self.calls: list[tuple[str, UUID]] = []

    async def brief(
        self, *, user_id: UUID, workspace_id: UUID, changeset_id: UUID
    ) -> ChangesetBrief | None:
        if changeset_id not in self.ids:
            return None
        return ChangesetBrief(
            changeset_id,
            "Rename page",
            "I want to rename the page Roadmap to Plan.",
            "awaiting_approval",
        )

    async def approve(self, *, user_id: UUID, workspace_id: UUID, changeset_id: UUID) -> str:
        self.calls.append(("approve", changeset_id))
        return "applied"

    async def reject(self, *, user_id: UUID, workspace_id: UUID, changeset_id: UUID) -> str:
        self.calls.append(("reject", changeset_id))
        return "rejected"


def providers(asr: FakeASR | None = None, tts: FakeTTS | None = None) -> VoiceProviders:
    return VoiceProviders(asr or FakeASR(), tts or FakeTTS(), FakeVAD())


def make_runtime(
    transport: FakeTransport,
    *,
    asr: FakeASR | None = None,
    tts: FakeTTS | None = None,
    settings: Settings | None = None,
    **kwargs: Any,
) -> VoiceRuntime:
    claims = TicketClaims(uuid4(), uuid4(), uuid4())
    rt = VoiceRuntime(
        transport=transport,
        claims=claims,
        mode=kwargs.pop("mode", "ask"),
        conversation_id=None,
        settings=settings or fake_settings(),
        providers=providers(asr, tts),
        session_factory=None,  # type: ignore[arg-type]
        ask_deps=lambda: object(),  # type: ignore[arg-type,return-value]
        **kwargs,
    )

    async def noop(*a: Any, **k: Any) -> None:
        return None

    rt._mark_voice = noop  # type: ignore[method-assign]
    return rt


async def say(rt: VoiceRuntime, trailing_ms: int = 1000) -> None:
    """Feed one real-speech utterance followed by silence (enough to endpoint)."""
    for f in frames(speech_pcm() + silence_pcm(trailing_ms)):
        rt.on_audio(f)
        if rt.queue.qsize() > 100:
            await asyncio.sleep(0.005)
