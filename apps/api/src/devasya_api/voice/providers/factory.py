"""Build the configured providers once per process (``app.state.voice_providers``)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from devasya_api.core.config import Settings
from devasya_api.voice.providers.base import (
    ASRProvider,
    ProviderStatus,
    TTSProvider,
    VADProvider,
)
from devasya_api.voice.providers.fake import FakeASR, FakeTTS, FakeVAD
from devasya_api.voice.providers.local import LocalASR, LocalTTS, SileroVAD
from devasya_api.voice.providers.openai_compat import OpenAICompatibleASR, OpenAICompatibleTTS
from devasya_api.voice.vad import EnergyVAD


@dataclass
class VoiceProviders:
    asr: ASRProvider | None
    tts: TTSProvider | None
    vad: VADProvider
    notes: list[str] = field(default_factory=list)

    @property
    def configured(self) -> bool:
        return self.asr is not None and self.tts is not None

    def asr_status(self) -> ProviderStatus | None:
        return self.asr.status() if self.asr else None

    def tts_status(self) -> ProviderStatus | None:
        return self.tts.status() if self.tts else None

    def missing(self) -> list[str]:
        out: list[str] = []
        for label, status in (("asr", self.asr_status()), ("tts", self.tts_status())):
            if status is None:
                out.append(f"{label}: VOICE_{label.upper()}_PROVIDER is disabled")
            else:
                out += [f"{label}: {m}" for m in status.missing]
        return out

    @property
    def available(self) -> bool:
        a, t = self.asr_status(), self.tts_status()
        return bool(a and t and a.available and t.available)

    async def aclose(self) -> None:
        for provider in (self.asr, self.tts):
            closer: Any = getattr(provider, "aclose", None)
            if closer is not None:
                await closer()


def build_vad(settings: Settings) -> VADProvider:
    if settings.voice_asr_provider == "fake" and settings.voice_tts_provider == "fake":
        return FakeVAD()
    if settings.voice_vad == "silero":
        silero = SileroVAD()
        if silero.status().available:
            return silero
    return EnergyVAD()


def build_providers(settings: Settings) -> VoiceProviders:
    asr: ASRProvider | None = None
    tts: TTSProvider | None = None
    if settings.voice_enabled:
        asr_kind, tts_kind = settings.voice_asr_provider, settings.voice_tts_provider
        if asr_kind == "local":
            asr = LocalASR(settings)
        elif asr_kind == "openai_compatible":
            asr = OpenAICompatibleASR(settings)
        elif asr_kind == "fake":
            asr = FakeASR()
        if tts_kind == "local":
            tts = LocalTTS(settings)
        elif tts_kind == "openai_compatible":
            tts = OpenAICompatibleTTS(settings)
        elif tts_kind == "fake":
            tts = FakeTTS()
    return VoiceProviders(asr, tts, build_vad(settings))
