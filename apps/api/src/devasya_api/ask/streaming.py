"""SSE response body: runs the pipeline in a task, sends heartbeats, detects disconnects."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import Protocol

import anyio

from devasya_api.ask.events import AskEvent
from devasya_api.ask.sse import HEARTBEAT, HEARTBEAT_SECONDS, encode_event

POLL_SECONDS = 1.0


class DisconnectProbe(Protocol):
    async def is_disconnected(self) -> bool: ...


async def sse_body(
    request: DisconnectProbe,
    events: AsyncIterator[AskEvent],
    *,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
    poll_seconds: float = POLL_SECONDS,
) -> AsyncIterator[str]:
    """Yield SSE frames. On disconnect the pipeline task is cancelled, which stops the
    provider stream and marks the assistant message ``cancelled``."""
    queue: asyncio.Queue[AskEvent | None] = asyncio.Queue()

    async def produce() -> None:
        try:
            async for event in events:
                queue.put_nowait(event)
        finally:
            queue.put_nowait(None)

    task = asyncio.create_task(produce())
    last_sent = time.monotonic()
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=poll_seconds)
            except TimeoutError:
                if await request.is_disconnected():
                    return
                if time.monotonic() - last_sent >= heartbeat_seconds:
                    last_sent = time.monotonic()
                    yield HEARTBEAT
                continue
            if event is None:
                return
            yield encode_event(event.name, event.data())
            last_sent = time.monotonic()
            if await request.is_disconnected():
                return
    finally:
        if not task.done():
            task.cancel()
        with anyio.CancelScope(shield=True), suppress(BaseException):
            await task
