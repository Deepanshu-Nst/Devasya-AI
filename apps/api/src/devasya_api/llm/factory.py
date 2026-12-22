"""Builds the configured LLM provider (``None`` when disabled)."""

from __future__ import annotations

from devasya_api.core.config import Settings
from devasya_api.llm.openai_compatible import OpenAICompatibleProvider
from devasya_api.llm.protocols import LLMProvider

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
}


def resolve_base_url(settings: Settings) -> str | None:
    if settings.llm_provider == "disabled":
        return None
    if settings.llm_provider == "openai_compatible":
        return settings.llm_base_url
    return settings.llm_base_url or DEFAULT_BASE_URLS[settings.llm_provider]


def build_llm_provider(settings: Settings) -> LLMProvider | None:
    base_url = resolve_base_url(settings)
    if base_url is None:
        return None
    return OpenAICompatibleProvider(
        name=settings.llm_provider,
        base_url=base_url,
        api_key=settings.llm_api_key,
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_output_tokens,
        timeout_seconds=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )
