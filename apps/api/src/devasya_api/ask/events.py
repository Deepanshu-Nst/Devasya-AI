"""Events produced by the Ask pipeline (mapped 1:1 to SSE events and to the JSON response)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from devasya_api.domain.ask import Message
from devasya_api.domain.graph import GraphContext


@dataclass(frozen=True, slots=True)
class ConversationEvent:
    conversation_id: UUID
    user_message_id: UUID
    assistant_message_id: UUID
    name: str = "conversation"

    def data(self) -> dict[str, Any]:
        return {
            "conversation_id": str(self.conversation_id),
            "user_message_id": str(self.user_message_id),
            "assistant_message_id": str(self.assistant_message_id),
        }


@dataclass(frozen=True, slots=True)
class StatusEvent:
    stage: Literal["retrieving", "reranking", "generating"]
    name: str = "status"

    def data(self) -> dict[str, Any]:
        return {"stage": self.stage}


@dataclass(frozen=True, slots=True)
class RetrievalEvent:
    candidates: int
    evidence: int
    name: str = "retrieval"

    def data(self) -> dict[str, Any]:
        return {"candidates": self.candidates, "evidence": self.evidence}


@dataclass(frozen=True, slots=True)
class GraphEvent:
    """Knowledge-graph context, sent after ``retrieval`` and before any token (M7)."""

    context: GraphContext
    name: str = "graph"

    def data(self) -> dict[str, Any]:
        return self.context.model_dump(mode="json")


@dataclass(frozen=True, slots=True)
class DeltaEvent:
    text: str
    name: str = "delta"

    def data(self) -> dict[str, Any]:
        return {"text": self.text}


@dataclass(frozen=True, slots=True)
class DoneEvent:
    message: Message
    name: str = "done"

    def data(self) -> dict[str, Any]:
        return {"message": self.message.model_dump(mode="json")}


@dataclass(frozen=True, slots=True)
class ErrorEvent:
    code: str
    message: str
    status_code: int = 500
    name: str = "error"

    def data(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message}


AskEvent = (
    ConversationEvent
    | StatusEvent
    | RetrievalEvent
    | GraphEvent
    | DeltaEvent
    | DoneEvent
    | ErrorEvent
)
