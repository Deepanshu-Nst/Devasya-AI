"""Local providers: faster-whisper ASR, Kokoro TTS, Silero VAD.

The ``speech`` extra is optional: every import is lazy, a missing extra or model file turns the
provider *unavailable* with a ``missing`` entry and the app still starts. Models load once per
process (thread-safe) and inference runs in worker threads, never on the event loop.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import logging
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from devasya_api.core.config import Settings
from devasya_api.voice.providers.base import PartialCallback, ProviderError, ProviderStatus

logger = logging.getLogger("devasya_api.voice.providers")

MAX_UTTERANCE_BYTES_SLACK = 32000 * 5
# One shared pool: Whisper and Kokoro are CPU-bound; two workers let a TTS sentence and an ASR
# partial overlap without oversubscribing a laptop.
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="voice-infer")


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


async def _in_thread(fn: Any, *args: Any) -> Any:
    return await asyncio.get_running_loop().run_in_executor(_POOL, fn, *args)


class LocalASRStream:
    streaming_partials = True

    def __init__(self, provider: LocalASR) -> None:
        self._provider = provider
        self._buffer = bytearray()
        self._callback: PartialCallback | None = None
        self._task: asyncio.Task[None] | None = None
        self._active = False
        self._last_partial = ""
        self._max_bytes = provider.max_utterance_bytes

    async def start_utterance(self, utterance_id: str, on_partial: PartialCallback) -> None:
        await self._stop_loop()
        self._buffer = bytearray()
        self._last_partial = ""
        self._callback = on_partial
        self._active = True
        self._task = asyncio.create_task(self._partial_loop(), name="voice-asr-partials")

    async def push(self, pcm: bytes) -> None:
        if self._active and len(self._buffer) < self._max_bytes:
            self._buffer.extend(pcm)

    async def _partial_loop(self) -> None:
        interval = self._provider.partial_interval_s
        decoded_bytes = 0
        # Single flight: the next decode starts only after the previous one returned.
        while self._active:
            await asyncio.sleep(interval)
            if not self._active or len(self._buffer) == decoded_bytes:
                continue
            snapshot = bytes(self._buffer)
            decoded_bytes = len(snapshot)
            try:
                text = await self._provider.transcribe(snapshot)
            except ProviderError:
                return
            if self._active and text and text != self._last_partial and self._callback:
                self._last_partial = text
                await self._callback(text)

    async def _stop_loop(self) -> None:
        self._active = False
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def finalize(self) -> str:
        await self._stop_loop()
        audio = bytes(self._buffer)
        self._buffer = bytearray()
        self._callback = None
        return await self._provider.transcribe(audio)

    async def cancel(self) -> None:
        await self._stop_loop()
        self._buffer = bytearray()
        self._callback = None

    async def close(self) -> None:
        await self.cancel()


class LocalASR:
    name = "local"
    streaming_partials = True

    def __init__(self, settings: Settings) -> None:
        self.model = settings.voice_asr_model
        self.partial_interval_s = settings.voice_partial_interval_ms / 1000
        self.max_utterance_bytes = (
            settings.voice_max_utterance_seconds * 32000 + MAX_UTTERANCE_BYTES_SLACK
        )
        self._settings = settings
        self._transcriber: Any = None
        self._load_error: str | None = None

    def _get(self) -> Any:
        if self._transcriber is None:
            module = importlib.import_module("devasya_ml.speech.whisper")
            self._transcriber = module.WhisperTranscriber(
                self.model,
                device=self._settings.voice_asr_device,
                compute_type=self._settings.voice_asr_compute_type,
                language=self._settings.voice_asr_language,
            )
        return self._transcriber

    def status(self) -> ProviderStatus:
        missing = [] if _has("faster_whisper") else ["faster-whisper (uv sync --extra speech)"]
        if self._load_error:
            missing.append(self._load_error)
        return ProviderStatus(not missing, "local", missing)

    def create_stream(self) -> LocalASRStream:
        return LocalASRStream(self)

    def _load_and_transcribe(self, pcm: bytes) -> str:
        audio = importlib.import_module("devasya_ml.speech.audio")
        return str(self._get().transcribe(audio.pcm16_to_float32(pcm)))

    async def transcribe(self, pcm: bytes) -> str:
        try:
            return str(await _in_thread(self._load_and_transcribe, pcm))
        except Exception as exc:  # noqa: BLE001
            self._load_error = f"whisper model {self.model!r} unavailable"
            logger.error("local asr failed", extra={"error_type": type(exc).__name__})  # noqa: TRY400
            raise ProviderError("asr_failed") from None

    async def warm(self) -> None:
        if not _has("faster_whisper"):
            return
        try:
            await _in_thread(self._get().load)
        except Exception as exc:  # noqa: BLE001
            self._load_error = f"whisper model {self.model!r} unavailable"
            logger.warning("asr warm-up failed", extra={"error_type": type(exc).__name__})


class LocalTTS:
    name = "local"
    sample_rate = 24000
    SLICE_SAMPLES = 2400  # 100 ms

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._voice = settings.voice_tts_voice
        self._synth: Any = None
        self._voices: list[str] | None = None
        self._load_error: str | None = None

    def _get(self) -> Any:
        if self._synth is None:
            module = importlib.import_module("devasya_ml.speech.kokoro")
            self._synth = module.KokoroSynthesizer(self._settings.voice_tts_model_dir, self._voice)
        return self._synth

    def _missing_files(self) -> list[str]:
        directory = self._settings.voice_tts_model_dir
        from_ml = ["kokoro-v1.0.int8.onnx", "voices-v1.0.bin"]
        return [f"{directory / n}" for n in from_ml if not (directory / n).is_file()]

    def status(self) -> ProviderStatus:
        missing: list[str] = []
        if not _has("kokoro_onnx"):
            missing.append("kokoro-onnx (uv sync --extra speech)")
        missing += self._missing_files()
        if self._load_error:
            missing.append(self._load_error)
        return ProviderStatus(not missing, "local", missing)

    def voices(self) -> list[str]:
        if self._voices is None:
            try:
                self._voices = list(self._get().voices())
            except Exception:  # noqa: BLE001
                return [self._voice]
        return self._voices

    def _synthesize(self, text: str, voice: str | None) -> bytes:
        audio = importlib.import_module("devasya_ml.speech.audio")
        return bytes(audio.float32_to_pcm16(self._get().synthesize(text, voice)))

    async def stream(self, text: str, voice: str | None = None) -> AsyncIterator[bytes]:
        chosen = voice if voice and voice in (self._voices or [voice]) else None
        try:
            pcm = await _in_thread(self._synthesize, text, chosen)
        except Exception as exc:  # noqa: BLE001
            self._load_error = "kokoro synthesis failed"
            logger.error("local tts failed", extra={"error_type": type(exc).__name__})  # noqa: TRY400
            raise ProviderError("tts_failed") from None
        step = self.SLICE_SAMPLES * 2
        for start in range(0, len(pcm), step):
            yield pcm[start : start + step]
            await asyncio.sleep(0)

    async def warm(self) -> None:
        if self.status().available:
            try:
                await _in_thread(self.voices)
            except Exception as exc:  # noqa: BLE001
                logger.warning("tts warm-up failed", extra={"error_type": type(exc).__name__})


class SileroVADStream:
    window_samples = 512

    def __init__(self) -> None:
        module = importlib.import_module("devasya_ml.speech.silero")
        self._stream: Any = module.SileroStream()

    def probability(self, window: bytes) -> float:
        import numpy as np  # speech extra only; the slim API image has no numpy

        samples = np.frombuffer(window, dtype="<i2").astype(np.float32) / 32768.0
        return float(self._stream.probability(samples))

    def reset(self) -> None:
        self._stream.reset()


class SileroVAD:
    name = "silero"

    def status(self) -> ProviderStatus:
        if _has("faster_whisper") and _has("onnxruntime"):
            return ProviderStatus(True, "silero")
        return ProviderStatus(False, "silero", ["faster-whisper (uv sync --extra speech)"])

    def create_stream(self) -> SileroVADStream:
        return SileroVADStream()
