"""Audio builders for voice tests (real speech from the committed fixture, synthetic noise)."""

from __future__ import annotations

import importlib.util
import random
import struct
import wave
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "voice" / "question.wav"
FRAME = 640  # 20 ms of PCM16 at 16 kHz
SPEECH_TEXT = "What is reciprocal rank fusion?"
HAS_SPEECH_EXTRA = importlib.util.find_spec("faster_whisper") is not None


def speech_pcm() -> bytes:
    with wave.open(str(FIXTURE), "rb") as wav:
        assert wav.getframerate() == 16000 and wav.getnchannels() == 1  # noqa: PT018
        return wav.readframes(wav.getnframes())


def silence_pcm(ms: int) -> bytes:
    return b"\x00" * (16 * ms * 2)


def noise_pcm(ms: int, rms: float = 0.01, seed: int = 7) -> bytes:
    rng = random.Random(seed)  # noqa: S311 - deterministic test noise
    amp = rms * 32768 * 1.7320508  # uniform noise: rms = amp / sqrt(3)
    samples = [int(rng.uniform(-amp, amp)) for _ in range(16 * ms)]
    return struct.pack(f"<{len(samples)}h", *samples)


def frames(pcm: bytes, size: int = FRAME) -> list[bytes]:
    return [pcm[i : i + size] for i in range(0, len(pcm), size)]
