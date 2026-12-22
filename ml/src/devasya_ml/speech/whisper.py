"""faster-whisper wrapper: one lazily loaded model per process, float32 arrays only."""

from __future__ import annotations

import importlib
import threading
from typing import Any

import numpy as np
from numpy.typing import NDArray


class SpeechExtraMissingError(RuntimeError):
    """The ``speech`` extra (or a model file) is not installed."""


class WhisperTranscriber:
    """Thread-safe lazy ``WhisperModel`` wrapper.

    Audio is always passed as a float32 numpy array (16 kHz mono); file paths are never used.
    """

    def __init__(
        self,
        model: str = "base.en",
        *,
        device: str = "cpu",
        compute_type: str = "int8",
        language: str | None = "en",
    ) -> None:
        self.model_name = model
        self._device = device
        self._compute_type = compute_type
        self._language = language
        self._model: Any = None
        self._load_lock = threading.Lock()

    def load(self) -> None:
        if self._model is not None:
            return
        with self._load_lock:
            if self._model is not None:
                return
            try:
                module = importlib.import_module("faster_whisper")
            except ImportError as exc:
                raise SpeechExtraMissingError("faster-whisper (speech extra)") from exc
            try:
                self._model = module.WhisperModel(
                    self.model_name, device=self._device, compute_type=self._compute_type
                )
            except Exception as exc:  # model download/load failures are provider-unavailable
                raise SpeechExtraMissingError(f"whisper model {self.model_name!r}") from exc

    def transcribe(self, audio: NDArray[np.float32]) -> str:
        self.load()
        if audio.size < 1600:  # < 100 ms carries nothing recognisable
            return ""
        segments, _info = self._model.transcribe(
            np.ascontiguousarray(audio, dtype=np.float32),
            language=self._language,
            beam_size=1,
            condition_on_previous_text=False,
            vad_filter=False,
            without_timestamps=True,
        )
        return " ".join(s.text.strip() for s in segments).strip()
