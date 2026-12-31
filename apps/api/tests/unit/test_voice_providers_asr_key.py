"""The ASR key falls back to the LLM key only for the same host."""

from __future__ import annotations

from devasya_api.core.config import Settings
from devasya_api.voice.providers.openai_compat import _asr_key


def _settings(**kw: object) -> Settings:
    base = {"llm_provider": "groq", "llm_model": "m", "llm_api_key": "llm-key", "_env_file": None}
    return Settings(**{**base, **kw})  # type: ignore[arg-type]


def test_reuses_the_llm_key_on_the_same_host() -> None:
    assert _asr_key(_settings(), "https://api.groq.com/openai/v1") == "llm-key"


def test_never_sends_the_llm_key_elsewhere() -> None:
    assert _asr_key(_settings(), "https://speech.example.com/v1") is None


def test_explicit_asr_key_wins() -> None:
    s = _settings(voice_asr_api_key="asr-key")
    assert _asr_key(s, "https://speech.example.com/v1") == "asr-key"
