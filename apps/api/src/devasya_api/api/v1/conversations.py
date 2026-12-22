"""Conversations API (contract section 7). Visible only to the creator."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.core.config import Settings
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.ask import ConversationCreate, ConversationDetail, ConversationSummary
from devasya_api.domain.schemas import Paginated
from devasya_api.services import conversations


def interrupted_after_seconds(settings: Settings) -> float:
    """Age after which a still-streaming assistant message counts as interrupted."""
    return 2 * settings.llm_timeout_seconds


router = APIRouter(prefix="/workspaces/{workspace_id}/conversations", tags=["conversations"])


@router.get("", response_model=Paginated[ConversationSummary])
async def list_conversations(
    workspace_id: UUID,
    principal: PrincipalDep,
    session: TenantSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Paginated[ConversationSummary]:
    return await conversations.list_conversations(
        session, principal.user_id, workspace_id, limit, cursor
    )


@router.post("", status_code=201, response_model=ConversationSummary)
async def create_conversation(
    workspace_id: UUID,
    body: ConversationCreate,
    principal: PrincipalDep,
    session: TenantSession,
) -> ConversationSummary:
    return await conversations.create_conversation(
        session, principal.user_id, workspace_id, body.title
    )


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    workspace_id: UUID,
    conversation_id: UUID,
    request: Request,
    principal: PrincipalDep,
    session: TenantSession,
) -> ConversationDetail:
    stale_after = interrupted_after_seconds(request.app.state.settings)
    return await conversations.get_conversation(
        session, principal.user_id, workspace_id, conversation_id, stale_after
    )


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    workspace_id: UUID, conversation_id: UUID, principal: PrincipalDep, session: TenantSession
) -> Response:
    await conversations.delete_conversation(
        session, principal.user_id, workspace_id, conversation_id
    )
    return Response(status_code=204)
