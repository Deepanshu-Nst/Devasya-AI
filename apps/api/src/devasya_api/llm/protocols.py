"""LLM provider interface."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMProvider(Protocol):
    """Provider-neutral chat completion interface."""

    name: str

    async def complete(self, messages: Sequence[ChatMessage], *, model: str) -> str: ...

    def stream(self, messages: Sequence[ChatMessage], *, model: str) -> AsyncIterator[str]: ...


class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0


@runtime_checkable
class UsageAwareProvider(Protocol):
    """Optional extension: providers that can report token usage implement these as well."""

    async def complete_with_usage(
        self, messages: Sequence[ChatMessage], *, model: str
    ) -> tuple[str, TokenUsage | None]: ...

    def stream_with_usage(
        self, messages: Sequence[ChatMessage], *, model: str
    ) -> AsyncIterator[str | TokenUsage]: ...
