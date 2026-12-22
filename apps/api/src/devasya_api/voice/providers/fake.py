"""FAKE voice providers: deterministic test doubles. Never used outside development/test.

Everything here is labelled ``fake`` in ``/voice/config`` (provider name ``fake``) so results can
never be mistaken for real recognition or synthesis.
"""

from __future__ import annotations

import asyncio
import math
import struct
from collections.abc import AsyncIterator

from devasya_api.voice.providers.base import (
    PartialCallback,
    ProviderError,
    ProviderStatus,
)

FAKE_SAMPLE_RATE = 24000
_BYTES_PER_SECOND_IN = 32000


class FakeASRStream:
    """FAKE ASR. The transcript is the scripted text (or ``heard N ms``) and is derived only from
    the amount of audio received, so it is deterministic."""

    streaming_partials = True

    def __init__(self, script: list[str], fail_after_bytes: int | None) -> None:
        self._script = script
        self._fail_after = fail_after_bytes
        self._received = 0
        self._callback: PartialCallback | None = None
        self._utterance = 0
        self._announced = 0

    async def start_utterance(self, utterance_id: str, on_partial: PartialCallback) -> None:
        self._callback = on_partial
        self._received = 0
        self._announced = 0

    async def push(self, pcm: bytes) -> None:
        self._received += len(pcm)
        if self._fail_after is not None and self._received >= self._fail_after:
            raise ProviderError("asr_failed")
        steps = self._received // (_BYTES_PER_SECOND_IN // 2)  # one partial per 500 ms
        if steps > self._announced and self._callback is not None:
            self._announced = steps
            await self._callback(f"fake partial {steps}")

    async def finalize(self) -> str:
        text = self._script[self._utterance % len(self._script)] if self._script else ""
        self._utterance += 1
        self._callback = None
        return text

    async def cancel(self) -> None:
        self._callback = None

    async def close(self) -> None:
        self._callback = None


class FakeASR:
    name = "fake"
    model = "fake-asr"
    streaming_partials = True

    def __init__(
        self, script: list[str] | None = None, fail_after_bytes: int | None = None
    ) -> None:
        self.script = script if script is not None else ["what is reciprocal rank fusion"]
        self.fail_after_bytes = fail_after_bytes
        self.streams: list[FakeASRStream] = []

    def status(self) -> ProviderStatus:
        return ProviderStatus(True, "fake", is_fake=True)

    def create_stream(self) -> FakeASRStream:
        stream = FakeASRStream(self.script, self.fail_after_bytes)
        self.streams.append(stream)
        return stream

    async def warm(self) -> None:
        return None


class FakeTTS:
    """FAKE TTS: a quiet 220 Hz tone, 100 ms per 6 characters, in 20 ms chunks."""

    name = "fake"
    sample_rate = FAKE_SAMPLE_RATE

    def __init__(self, chunk_delay_s: float = 0.0, fail: bool = False) -> None:
        self.chunk_delay_s = chunk_delay_s
        self.fail = fail
        self.requests = 0

    def status(self) -> ProviderStatus:
        return ProviderStatus(True, "fake", is_fake=True)

    def voices(self) -> list[str]:
        return ["fake-voice"]

    async def warm(self) -> None:
        return None

    async def stream(self, text: str, voice: str | None = None) -> AsyncIterator[bytes]:
        self.requests += 1
        if self.fail:
            raise ProviderError("tts_failed")
        total = max(1, len(text) // 6) * self.sample_rate // 10
        chunk = self.sample_rate // 50
        for start in range(0, total, chunk):
            n = min(chunk, total - start)
            yield struct.pack(
                f"<{n}h",
                *(
                    int(2000 * math.sin(2 * math.pi * 220 * (start + i) / self.sample_rate))
                    for i in range(n)
                ),
            )
            await asyncio.sleep(self.chunk_delay_s)


class FakeVADStream:
    """FAKE VAD: speech iff the window's peak amplitude exceeds ~1.5 % of full scale."""

    window_samples = 512

    def probability(self, window: bytes) -> float:
        samples = struct.unpack(f"<{len(window) // 2}h", window)
        return 1.0 if samples and max(abs(s) for s in samples) > 500 else 0.0

    def reset(self) -> None:
        return None


class FakeVAD:
    name = "fake"

    def status(self) -> ProviderStatus:
        return ProviderStatus(True, "fake", is_fake=True)

    def create_stream(self) -> FakeVADStream:
        return FakeVADStream()
