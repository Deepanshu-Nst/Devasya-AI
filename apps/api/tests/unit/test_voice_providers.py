"""Provider adapters: availability reporting, OpenAI-compatible HTTP wire format, local models."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from devasya_api.core.config import Settings
from devasya_api.voice.providers import local as local_module
from devasya_api.voice.providers.base import ProviderError
from devasya_api.voice.providers.factory import build_providers
from devasya_api.voice.providers.local import LocalASR, LocalTTS
from devasya_api.voice.providers.openai_compat import OpenAICompatibleASR, OpenAICompatibleTTS

from .voice_support import HAS_SPEECH_EXTRA, silence_pcm, speech_pcm

MODEL_DIR = Path.home() / ".cache" / "devasya" / "kokoro"
HAS_MODELS = HAS_SPEECH_EXTRA and (MODEL_DIR / "kokoro-v1.0.int8.onnx").is_file()


def settings(**kw: Any) -> Settings:
    return Settings(_env_file=None, app_env="test", **kw)


def test_disabled_providers_make_voice_unconfigured() -> None:
    p = build_providers(settings())
    assert not p.configured and not p.available  # noqa: PT018
    assert p.missing() == [
        "asr: VOICE_ASR_PROVIDER is disabled",
        "tts: VOICE_TTS_PROVIDER is disabled",
    ]


def test_missing_extra_and_model_files_are_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(local_module, "_has", lambda _m: False)
    p = build_providers(
        settings(
            voice_asr_provider="local", voice_tts_provider="local", voice_tts_model_dir=tmp_path
        )
    )
    assert p.configured and not p.available  # noqa: PT018
    missing = p.missing()
    assert any("faster-whisper" in m for m in missing)
    assert any("kokoro-onnx" in m for m in missing)
    assert sum("kokoro-v1.0.int8.onnx" in m or "voices-v1.0.bin" in m for m in missing) == 2
    assert p.vad.name == "energy"  # silero unavailable -> energy fallback


def test_openai_compatible_requires_base_url() -> None:
    p = build_providers(
        settings(
            voice_asr_provider="openai_compatible",
            voice_asr_base_url="http://asr.test/v1",
            voice_tts_provider="openai_compatible",
            voice_tts_base_url="http://tts.test/v1",
        )
    )
    assert p.available and p.asr is not None and p.asr.streaming_partials is False  # noqa: PT018


async def test_openai_asr_posts_wav_once_and_never_emits_partials() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"text": " hello there "})

    s = settings(
        voice_asr_provider="openai_compatible",
        voice_asr_base_url="http://asr.test/v1",
        voice_asr_api_key=SecretStr("sk-test"),
        voice_asr_model="whisper-x",
    )
    asr = OpenAICompatibleASR(s, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    stream = asr.create_stream()
    partials: list[str] = []

    async def on_partial(text: str) -> None:
        partials.append(text)

    await stream.start_utterance("u1", on_partial)
    await stream.push(speech_pcm())
    await asyncio.sleep(0.05)
    assert seen == []  # nothing is sent before the endpoint
    assert await stream.finalize() == "hello there"
    assert partials == [] and len(seen) == 1  # noqa: PT018
    request = seen[0]
    assert request.url.path == "/v1/audio/transcriptions"
    assert request.headers["authorization"] == "Bearer sk-test"
    body = request.read()
    assert b"RIFF" in body and b"whisper-x" in body  # noqa: PT018


async def test_openai_asr_error_becomes_provider_error() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    s = settings(voice_asr_provider="openai_compatible", voice_asr_base_url="http://asr.test/v1")
    stream = OpenAICompatibleASR(s, client).create_stream()
    await stream.start_utterance("u", lambda _t: asyncio.sleep(0))
    await stream.push(b"\x01\x00" * 1600)
    with pytest.raises(ProviderError):
        await stream.finalize()


async def test_openai_tts_streams_pcm_with_sample_alignment() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["json"] = json.loads(request.read())
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(200, content=b"\x01\x00\x02\x00\x03\x00")

    s = settings(
        voice_tts_provider="openai_compatible",
        voice_tts_base_url="http://tts.test/v1",
        voice_tts_api_key=SecretStr("sk-tts"),
    )
    tts = OpenAICompatibleTTS(s, httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    out = b"".join([c async for c in tts.stream("Hello there.")])
    assert out == b"\x01\x00\x02\x00\x03\x00"
    assert (  # noqa: PT018
        captured["json"]["response_format"] == "pcm" and captured["json"]["input"] == "Hello there."
    )
    assert captured["auth"] == "Bearer sk-tts"


async def test_openai_tts_http_error_becomes_provider_error() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    s = settings(voice_tts_provider="openai_compatible", voice_tts_base_url="http://tts.test/v1")
    with pytest.raises(ProviderError):
        _ = [c async for c in OpenAICompatibleTTS(s, client).stream("x")]


@pytest.mark.skipif(not HAS_MODELS, reason="speech extra / Kokoro models not installed")
async def test_local_asr_partials_and_final_on_real_speech() -> None:
    asr = LocalASR(settings(voice_asr_provider="local", voice_partial_interval_ms=200))
    stream = asr.create_stream()
    partials: list[str] = []

    async def on_partial(text: str) -> None:
        partials.append(text)

    await stream.start_utterance("u1", on_partial)
    pcm = speech_pcm() + silence_pcm(300)
    for i in range(0, len(pcm), 640):
        await stream.push(pcm[i : i + 640])
        await asyncio.sleep(0.02)
    final = await stream.finalize()
    assert "reciprocal rank fusion" in final.lower()
    assert partials, "expected at least one partial while the utterance was growing"
    await stream.close()


@pytest.mark.skipif(not HAS_MODELS, reason="speech extra / Kokoro models not installed")
async def test_local_tts_streams_pcm16_at_24k() -> None:
    tts = LocalTTS(settings(voice_tts_provider="local"))
    assert tts.status().available and tts.sample_rate == 24000  # noqa: PT018
    chunks = [c async for c in tts.stream("Hello from Devasya.")]
    pcm = b"".join(chunks)
    assert len(pcm) > 24000 * 2 * 0.5 and len(pcm) % 2 == 0  # noqa: PT018
    assert (
        max(
            abs(int.from_bytes(pcm[i : i + 2], "little", signed=True))
            for i in range(0, len(pcm), 200)
        )
        > 500
    )
    assert "af_heart" in tts.voices()
