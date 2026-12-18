"""LLM provider interface."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Literal, Protocol

from pydantic import BaseModel


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMProvider(Protocol):
    """Provider-neutral chat completion interface."""

    name: str

    async def complete(self, messages: Sequence[ChatMessage], *, model: str) -> str: ...

    def stream(self, messages: Sequence[ChatMessage], *, model: str) -> AsyncIterator[str]: ...
