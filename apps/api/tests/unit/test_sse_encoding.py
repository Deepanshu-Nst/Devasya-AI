"""SSE frames and the streaming body (heartbeat, disconnect)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from devasya_api.ask.events import AskEvent, DeltaEvent, StatusEvent
from devasya_api.ask.sse import HEARTBEAT, SSE_HEADERS, encode_event
from devasya_api.ask.streaming import sse_body


def test_encode_event_frame_shape() -> None:
    frame = encode_event("delta", {"text": "line1\nline2 é"})
    assert frame.startswith("event: delta\ndata: ")
    assert frame.endswith("\n\n")
    lines = frame.split("\n")
    assert len(lines) == 4  # event, data, blank, blank: no raw newline inside the JSON
    assert json.loads(lines[1].removeprefix("data: ")) == {"text": "line1\nline2 é"}


def test_headers() -> None:
    assert SSE_HEADERS["Cache-Control"] == "no-cache"
    assert SSE_HEADERS["X-Accel-Buffering"] == "no"
    assert HEARTBEAT.startswith(":")


class _Probe:
    def __init__(self, disconnect_after: int | None = None) -> None:
        self.calls = 0
        self.after = disconnect_after

    async def is_disconnected(self) -> bool:
        self.calls += 1
        return self.after is not None and self.calls > self.after


async def test_body_streams_events_in_order() -> None:
    async def events() -> AsyncIterator[AskEvent]:
        yield StatusEvent("retrieving")
        yield DeltaEvent("hi")

    frames = [f async for f in sse_body(_Probe(), events())]
    assert frames == [
        'event: status\ndata: {"stage":"retrieving"}\n\n',
        'event: delta\ndata: {"text":"hi"}\n\n',
    ]


async def test_heartbeat_when_idle() -> None:
    release = asyncio.Event()

    async def events() -> AsyncIterator[AskEvent]:
        await release.wait()
        yield DeltaEvent("late")

    frames: list[str] = []
    async for frame in sse_body(_Probe(), events(), heartbeat_seconds=0.05, poll_seconds=0.02):
        frames.append(frame)
        if len(frames) == 2:
            release.set()
        if len(frames) > 3:
            break
    assert frames[0] == HEARTBEAT
    assert frames[1] == HEARTBEAT
    assert any("late" in f for f in frames)


async def test_disconnect_cancels_the_pipeline() -> None:
    cancelled = asyncio.Event()

    async def events() -> AsyncIterator[AskEvent]:
        try:
            yield DeltaEvent("a")
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    frames = [f async for f in sse_body(_Probe(disconnect_after=1), events(), poll_seconds=0.02)]
    assert len(frames) == 1
    assert cancelled.is_set()
