"""OpenAI-compatible HTTP providers (``/audio/transcriptions``, ``/audio/speech``).

The API key is read from settings and only ever placed in the Authorization header. Request and
response bodies (audio, transcripts) are never logged.
"""

from __future__ import annotations

import io
import logging
import wave
from collections.abc import AsyncIterator
from urllib.parse import urlsplit

import httpx

from devasya_api.core.config import Settings
from devasya_api.voice.providers.base import PartialCallback, ProviderError, ProviderStatus

logger = logging.getLogger("devasya_api.voice.providers")
TIMEOUT = httpx.Timeout(30.0, connect=5.0)


def _headers(key: str | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"} if key else {}


def wav_bytes(pcm: bytes, sample_rate: int = 16000) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return out.getvalue()


class OpenAIASRStream:
    """Final-only recognition: audio is buffered and posted once at the endpoint."""

    streaming_partials = False

    def __init__(self, provider: OpenAICompatibleASR) -> None:
        self._provider = provider
        self._buffer = bytearray()

    async def start_utterance(self, utterance_id: str, on_partial: PartialCallback) -> None:
        self._buffer = bytearray()  # partials are unsupported: the callback is never used

    async def push(self, pcm: bytes) -> None:
        if len(self._buffer) < self._provider.max_bytes:
            self._buffer.extend(pcm)

    async def finalize(self) -> str:
        audio, self._buffer = bytes(self._buffer), bytearray()
        return await self._provider.transcribe(audio)

    async def cancel(self) -> None:
        self._buffer = bytearray()

    async def close(self) -> None:
        self._buffer = bytearray()


def _asr_key(settings: Settings, base: str) -> str | None:
    """VOICE_ASR_API_KEY, or the LLM key when speech goes to the same host as the LLM (e.g.
    Groq Whisper next to Groq chat). The LLM key is never sent to any other host."""
    if settings.voice_asr_api_key is not None:
        return settings.voice_asr_api_key.get_secret_value() or None
    from devasya_api.llm.factory import resolve_base_url

    llm_base = resolve_base_url(settings) if settings.llm_provider != "disabled" else None
    if settings.llm_api_key is None or not llm_base or not base:
        return None
    if urlsplit(llm_base).netloc.lower() != urlsplit(base).netloc.lower():
        return None
    return settings.llm_api_key.get_secret_value() or None


class OpenAICompatibleASR:
    name = "openai_compatible"
    streaming_partials = False

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.model = settings.voice_asr_model
        self._base = (settings.voice_asr_base_url or "").rstrip("/")
        self._key = _asr_key(settings, self._base)
        self._language = settings.voice_asr_language
        self._client = client
        self.max_bytes = settings.voice_max_utterance_seconds * 32000 + 160000

    def status(self) -> ProviderStatus:
        return (
            ProviderStatus(True, self.name)
            if self._base
            else ProviderStatus(False, self.name, ["VOICE_ASR_BASE_URL"])
        )

    def create_stream(self) -> OpenAIASRStream:
        return OpenAIASRStream(self)

    async def warm(self) -> None:
        return None

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def transcribe(self, pcm: bytes) -> str:
        if not pcm:
            return ""
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=TIMEOUT)
        data = {"model": self.model, "response_format": "json"}
        if self._language:
            data["language"] = self._language
        try:
            response = await self._client.post(
                f"{self._base}/audio/transcriptions",
                headers=_headers(self._key),
                data=data,
                files={"file": ("utterance.wav", wav_bytes(pcm), "audio/wav")},
            )
            response.raise_for_status()
            return str(response.json().get("text", "")).strip()
        except (httpx.HTTPError, ValueError) as exc:
            logger.error("openai asr failed", extra={"error_type": type(exc).__name__})  # noqa: TRY400
            raise ProviderError("asr_failed") from None


class OpenAICompatibleTTS:
    name = "openai_compatible"
    sample_rate = 24000

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._model = settings.voice_tts_model
        self._voice = settings.voice_tts_voice
        self._base = (settings.voice_tts_base_url or "").rstrip("/")
        self._key = (
            settings.voice_tts_api_key.get_secret_value() if settings.voice_tts_api_key else None
        )
        self._client = client

    def status(self) -> ProviderStatus:
        return (
            ProviderStatus(True, self.name)
            if self._base
            else ProviderStatus(False, self.name, ["VOICE_TTS_BASE_URL"])
        )

    def voices(self) -> list[str]:
        return [self._voice]

    async def warm(self) -> None:
        return None

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def stream(self, text: str, voice: str | None = None) -> AsyncIterator[bytes]:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=TIMEOUT)
        payload = {
            "model": self._model,
            "voice": voice or self._voice,
            "input": text,
            "response_format": "pcm",
        }
        carry = b""
        try:
            async with self._client.stream(
                "POST", f"{self._base}/audio/speech", headers=_headers(self._key), json=payload
            ) as response:
                response.raise_for_status()
                async for chunk in response.aiter_bytes():
                    data = carry + chunk
                    usable = len(data) - (len(data) % 2)  # keep 16-bit sample alignment
                    carry = data[usable:]
                    if usable:
                        yield data[:usable]
        except httpx.HTTPError as exc:
            logger.error("openai tts failed", extra={"error_type": type(exc).__name__})  # noqa: TRY400
            raise ProviderError("tts_failed") from None
