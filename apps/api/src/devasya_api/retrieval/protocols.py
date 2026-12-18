"""Retriever interface and result model."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, Field


class RetrievedChunk(BaseModel):
    """A passage with the fields needed to cite it."""

    chunk_id: UUID
    document_id: UUID
    workspace_id: UUID
    text: str
    score: float
    document_title: str | None = None
    source_uri: str | None = None
    start_offset: int | None = Field(default=None, ge=0)
    end_offset: int | None = Field(default=None, ge=0)


class Retriever(Protocol):
    """Workspace-scoped retrieval."""

    async def retrieve(
        self, *, workspace_id: UUID, query: str, limit: int = 10
    ) -> list[RetrievedChunk]: ...
