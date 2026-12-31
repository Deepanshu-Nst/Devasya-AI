"""PCM helpers (no heavy dependencies besides numpy)."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
from numpy.typing import NDArray


def pcm16_to_float32(pcm: bytes) -> NDArray[np.float32]:
    """PCM16LE bytes -> float32 in [-1, 1). A trailing odd byte is ignored."""
    usable = len(pcm) - (len(pcm) % 2)
    samples = np.frombuffer(pcm[:usable], dtype="<i2")
    return (samples.astype(np.float32) / 32768.0).astype(np.float32)


def float32_to_pcm16(samples: NDArray[np.float32]) -> bytes:
    """float32 in [-1, 1] -> PCM16LE bytes (clipped)."""
    clipped = np.clip(samples, -1.0, 1.0)
    return bytes((clipped * 32767.0).astype("<i2").tobytes())


def read_wav_pcm16(path: Path) -> tuple[bytes, int]:
    """Read a mono 16-bit WAV with the stdlib; returns (pcm bytes, sample rate)."""
    with wave.open(str(path), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise ValueError("expected a mono 16-bit WAV file")
        return wav.readframes(wav.getnframes()), wav.getframerate()
