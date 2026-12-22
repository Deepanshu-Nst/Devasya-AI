"""Conversation, message and Ask schemas (contract section 7)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from devasya_api.domain.graph import GraphContext

MessageStatus = Literal["pending", "streaming", "completed", "failed", "cancelled"]
MAX_TITLE_CHARS = 200
HARD_MAX_QUESTION_CHARS = 8000


class ConversationSummary(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_TITLE_CHARS)] = ""


class Citation(BaseModel):
    ref: str
    ordinal: int
    page_id: UUID
    block_id: UUID | None
    source_block_id: str | None
    source_revision: int
    page_title: str
    heading_path: list[str]
    excerpt: str
    route: str
    available: bool


class Message(BaseModel):
    id: UUID
    role: Literal["user", "assistant"]
    content: str
    status: MessageStatus
    error_code: str | None
    created_at: datetime
    completed_at: datetime | None
    citations: list[Citation]
    metadata: dict[str, Any]


class ConversationDetail(BaseModel):
    conversation: ConversationSummary
    messages: list[Message]


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=HARD_MAX_QUESTION_CHARS)
    conversation_id: UUID | None = None
    # Knowledge-graph retrieval in addition to hybrid retrieval (None: GRAPH_RAG_ENABLED).
    use_graph: bool | None = None


class AskResponse(BaseModel):
    conversation_id: UUID
    user_message: Message
    assistant_message: Message
    # Graph context (entities, inferred/confirmed facts, why each source was retrieved).
    # ``None`` when graph retrieval was not used. Facts are never citations.
    graph: GraphContext | None = None
