"""Streaming Silero VAD built on the model bundled with faster-whisper (no extra download)."""

from __future__ import annotations

import importlib
from typing import Any

import numpy as np
from numpy.typing import NDArray

from devasya_ml.speech.whisper import SpeechExtraMissingError

WINDOW = 512  # samples at 16 kHz (32 ms)
CONTEXT = 64


class SileroStream:
    """Stateful per-stream detector: feed 512-sample float32 windows, get speech probability."""

    def __init__(self) -> None:
        try:
            vad = importlib.import_module("faster_whisper.vad")
        except ImportError as exc:
            raise SpeechExtraMissingError("faster-whisper (speech extra)") from exc
        model: Any = vad.get_vad_model()
        self._session = model.session
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT), dtype=np.float32)

    def probability(self, window: NDArray[np.float32]) -> float:
        if window.shape[0] != WINDOW:
            raise ValueError(f"expected {WINDOW} samples")
        batch = np.concatenate([self._context, window.reshape(1, -1)], axis=1)
        out, self._h, self._c = self._session.run(
            None, {"input": batch.astype(np.float32), "h": self._h, "c": self._c}
        )
        self._context = window[-CONTEXT:].reshape(1, -1).copy()
        return float(out.reshape(-1)[0])
