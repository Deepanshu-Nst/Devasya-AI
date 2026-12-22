"""Kokoro ONNX wrapper: sentence-level synthesis at 24 kHz, lazily loaded once per process."""

from __future__ import annotations

import importlib
import threading
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from devasya_ml.speech.whisper import SpeechExtraMissingError

MODEL_FILE = "kokoro-v1.0.int8.onnx"
VOICES_FILE = "voices-v1.0.bin"
SAMPLE_RATE = 24000


def missing_model_files(model_dir: Path) -> list[str]:
    return [name for name in (MODEL_FILE, VOICES_FILE) if not (model_dir / name).is_file()]


class KokoroSynthesizer:
    def __init__(self, model_dir: Path, voice: str = "af_heart") -> None:
        self._dir = model_dir
        self.voice = voice
        self._kokoro: Any = None
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()  # one ONNX session; serialise inference

    def load(self) -> None:
        if self._kokoro is not None:
            return
        with self._lock:
            if self._kokoro is not None:
                return
            absent = missing_model_files(self._dir)
            if absent:
                raise SpeechExtraMissingError("kokoro model files: " + ", ".join(absent))
            try:
                module = importlib.import_module("kokoro_onnx")
            except ImportError as exc:
                raise SpeechExtraMissingError("kokoro-onnx (speech extra)") from exc
            self._kokoro = module.Kokoro(str(self._dir / MODEL_FILE), str(self._dir / VOICES_FILE))

    def voices(self) -> list[str]:
        self.load()
        return sorted(str(v) for v in self._kokoro.get_voices())

    def synthesize(self, text: str, voice: str | None = None) -> NDArray[np.float32]:
        """Blocking synthesis of one short text (call from a worker thread)."""
        self.load()
        with self._infer_lock:
            samples, _rate = self._kokoro.create(text, voice=voice or self.voice, speed=1.0)
        return np.asarray(samples, dtype=np.float32)
