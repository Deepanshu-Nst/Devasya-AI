"""Conversation, message and Ask schemas (contract section 7)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from devasya_api.domain.graph import GraphContext

MessageStatus = Literal["pending", "streaming", "completed", "failed", "cancelled"]
AnswerSpeed = Literal["auto", "fast", "deep"]
AnswerStyle = Literal["default", "concise", "formal", "explanatory"]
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


class WebSourceOut(BaseModel):
    """A web search result given to the model as ``[W#]`` (``metadata.web_sources``)."""

    ref: str
    title: str
    url: str
    snippet: str
    # True when the answer cites it (after validation).
    cited: bool = False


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
    # Web search results the answer could cite (``[W1]``...), in ref order. Empty when the
    # web was not searched. Same data as ``metadata.web_sources``.
    web_sources: list[WebSourceOut] = Field(default_factory=list)


def web_sources_of(metadata: dict[str, Any] | None) -> list[WebSourceOut]:
    """``metadata.web_sources`` as models; malformed entries are skipped."""
    raw = (metadata or {}).get("web_sources")
    sources: list[WebSourceOut] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            sources.append(WebSourceOut.model_validate(item))
        except ValueError:
            continue
    return sources


class ConversationDetail(BaseModel):
    conversation: ConversationSummary
    messages: list[Message]


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=HARD_MAX_QUESTION_CHARS)
    conversation_id: UUID | None = None
    # Knowledge-graph retrieval in addition to hybrid retrieval (None: GRAPH_RAG_ENABLED).
    use_graph: bool | None = None
    # Search the web before answering; results are cited as [W1]... (hybrid mode only).
    web_search: bool = False
    # "fast": a smaller model; "deep": more reasoning; "auto": the configured model.
    mode: AnswerSpeed = "auto"
    # Tone/format instruction added to the system prompt.
    style: AnswerStyle = "default"


class AskResponse(BaseModel):
    conversation_id: UUID
    user_message: Message
    assistant_message: Message
    # Graph context (entities, inferred/confirmed facts, why each source was retrieved).
    # ``None`` when graph retrieval was not used. Facts are never citations.
    graph: GraphContext | None = None


ConversationActionType = Literal["capture", "task"]


class ConversationActionCreate(BaseModel):
    """V0/V1: record something the composer did (a capture or a started task) in the thread.

    The client sends the user's words and the id of what was created; the server checks the
    id belongs to the workspace and writes the assistant line itself.
    """

    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID | None = None
    text: str = Field(min_length=1, max_length=HARD_MAX_QUESTION_CHARS * 4)
    # M10: what speech recognition heard when the user corrected it before confirming. Kept
    # in the user message's metadata so the original words are not lost.
    original_text: str | None = Field(default=None, min_length=1, max_length=2000)
    action: ConversationActionType
    page_id: UUID | None = None
    run_id: UUID | None = None


class ConversationActionResult(BaseModel):
    conversation_id: UUID
    user_message: Message
    assistant_message: Message
