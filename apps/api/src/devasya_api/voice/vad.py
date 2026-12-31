"""Voice activity detection and endpointing.

``EnergyVAD`` is the dependency-free fallback (RMS against a tracked noise floor). ``Endpointer``
turns a stream of 20 ms PCM frames into speech start / audio / speech end events:

* speech starts after ``min_speech_ms`` of detected speech (short clicks are ignored),
* a pre-roll buffer is replayed at speech start so the first syllable is kept,
* speech ends after ``endpoint_silence_ms`` of silence, or at ``max_utterance_ms``,
* silence outside an utterance is discarded, so ASR only ever receives speech segments plus the
  pre-roll and the bounded trailing silence.
"""

from __future__ import annotations

import math
import struct
from collections import deque
from dataclasses import dataclass
from typing import Literal

from devasya_api.voice.providers.base import ProviderStatus, VADStream

SAMPLE_RATE = 16000
WINDOW_SAMPLES = 512
WINDOW_BYTES = WINDOW_SAMPLES * 2
WINDOW_MS = WINDOW_SAMPLES * 1000 / SAMPLE_RATE  # 32 ms
GAP_TOLERANCE_MS = 96.0


class EnergyVADStream:
    """RMS detector with a noise floor that falls fast and rises slowly (never during speech)."""

    window_samples = WINDOW_SAMPLES
    MIN_ABS_RMS = 0.008
    RATIO = 3.0
    CALIBRATION_WINDOWS = 3

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.noise_floor = 0.0
        self._seen = 0

    def probability(self, window: bytes) -> float:
        samples = struct.unpack(f"<{len(window) // 2}h", window)
        rms = math.sqrt(sum(s * s for s in samples) / max(1, len(samples))) / 32768.0
        if self._seen < self.CALIBRATION_WINDOWS:
            # Seed the floor from the lowest of the first windows (speech may start at once).
            self.noise_floor = rms if self._seen == 0 else min(self.noise_floor, rms)
            self._seen += 1
        threshold = max(self.noise_floor * self.RATIO, self.MIN_ABS_RMS)
        ratio = rms / threshold
        if ratio < 1.0:
            alpha = 0.2 if rms < self.noise_floor else 0.02
            self.noise_floor = (1 - alpha) * self.noise_floor + alpha * rms
        return min(1.0, 0.5 * ratio)


class EnergyVAD:
    name = "energy"

    def status(self) -> ProviderStatus:
        return ProviderStatus(True, "energy")

    def create_stream(self) -> EnergyVADStream:
        return EnergyVADStream()


@dataclass(frozen=True, slots=True)
class SpeechStart:
    audio: bytes  # pre-roll + the speech that triggered the start
    kind: Literal["start"] = "start"


@dataclass(frozen=True, slots=True)
class SpeechAudio:
    audio: bytes
    kind: Literal["audio"] = "audio"


@dataclass(frozen=True, slots=True)
class SpeechEnd:
    reason: Literal["silence", "max_length"]
    kind: Literal["end"] = "end"


VadEvent = SpeechStart | SpeechAudio | SpeechEnd


class Endpointer:
    def __init__(
        self,
        stream: VADStream,
        *,
        threshold: float = 0.5,
        min_speech_ms: int = 250,
        endpoint_silence_ms: int = 700,
        max_utterance_ms: int = 30000,
        pre_roll_ms: int = 320,
    ) -> None:
        self._vad = stream
        self.threshold = threshold
        self.min_speech_ms = min_speech_ms
        self.endpoint_silence_ms = endpoint_silence_ms
        self.max_utterance_ms = max_utterance_ms
        self._pre_roll_ms = pre_roll_ms
        self._tail = b""
        self._pre: deque[bytes] = deque()
        self._speaking = False
        self._speech_ms = 0.0
        self._quiet_ms = 0.0
        self._silence_ms = 0.0
        self._utterance_ms = 0.0

    @property
    def speaking(self) -> bool:
        return self._speaking

    def reset(self) -> None:
        self._vad.reset()
        self._tail = b""
        self._pre.clear()
        self._speaking = False
        self._speech_ms = self._quiet_ms = self._silence_ms = self._utterance_ms = 0.0

    def _max_pre_windows(self) -> int:
        return (
            math.ceil((self._pre_roll_ms + self.min_speech_ms + GAP_TOLERANCE_MS) / WINDOW_MS) + 1
        )

    def feed(self, pcm: bytes) -> list[VadEvent]:
        data = self._tail + pcm
        usable = len(data) - (len(data) % WINDOW_BYTES)
        self._tail = data[usable:]
        events: list[VadEvent] = []
        for offset in range(0, usable, WINDOW_BYTES):
            events.extend(self._window(data[offset : offset + WINDOW_BYTES]))
        return events

    def _window(self, window: bytes) -> list[VadEvent]:
        is_speech = self._vad.probability(window) >= self.threshold
        if self._speaking:
            return self._in_speech(window, is_speech)
        self._pre.append(window)
        while len(self._pre) > self._max_pre_windows():
            self._pre.popleft()
        if is_speech:
            self._speech_ms += WINDOW_MS
            self._quiet_ms = 0.0
        else:
            self._quiet_ms += WINDOW_MS
            if self._quiet_ms > GAP_TOLERANCE_MS:
                self._speech_ms = 0.0
        if self._speech_ms >= self.min_speech_ms:
            audio = b"".join(self._pre)
            self._pre.clear()
            self._speaking = True
            self._silence_ms = 0.0
            self._utterance_ms = len(audio) / 2 * 1000 / SAMPLE_RATE
            return [SpeechStart(audio)]
        return []

    def _in_speech(self, window: bytes, is_speech: bool) -> list[VadEvent]:
        events: list[VadEvent] = [SpeechAudio(window)]
        self._utterance_ms += WINDOW_MS
        self._silence_ms = 0.0 if is_speech else self._silence_ms + WINDOW_MS
        reason: Literal["silence", "max_length"] | None = None
        if self._silence_ms >= self.endpoint_silence_ms:
            reason = "silence"
        elif self._utterance_ms >= self.max_utterance_ms:
            reason = "max_length"
        if reason is not None:
            events.append(SpeechEnd(reason))
            self._speaking = False
            self._speech_ms = self._quiet_ms = self._silence_ms = 0.0
            self._pre.clear()
        return events
