"""Agent runs API (contract section 1). Progress comes only from persisted run events."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.responses import StreamingResponse

from devasya_api.agents import service
from devasya_api.agents.service import AgentApi
from devasya_api.ask.pipeline import tenant_transaction
from devasya_api.ask.sse import HEARTBEAT, HEARTBEAT_SECONDS, SSE_HEADERS
from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.agents import (
    TERMINAL_STATUSES,
    AgentRun,
    AgentRunCreate,
    AgentRunDetail,
    AgentRunEvent,
)
from devasya_api.domain.schemas import Paginated

router = APIRouter(prefix="/workspaces/{workspace_id}/agent/runs", tags=["agent"])

SSE_POLL_SECONDS = 0.5
_BATCH = 200


def _api(request: Request) -> AgentApi:
    return AgentApi.from_state(request.app.state)


@router.post("", status_code=202, response_model=AgentRun)
async def create_run(
    workspace_id: UUID,
    body: AgentRunCreate,
    request: Request,
    response: Response,
    principal: PrincipalDep,
) -> AgentRun:
    created = await service.create_run(
        _api(request),
        user_id=principal.user_id,
        workspace_id=workspace_id,
        request=body.request,
        conversation_id=body.conversation_id,
        idempotency_key=body.idempotency_key,
        source="web",
        workflow=body.workflow,
        page_id=body.page_id,
    )
    if not created.created:
        response.status_code = 200
    return created.run


@router.get("", response_model=Paginated[AgentRun])
async def list_runs(
    workspace_id: UUID,
    principal: PrincipalDep,
    session: TenantSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> Paginated[AgentRun]:
    return await service.list_runs(session, principal.user_id, workspace_id, limit, cursor)


@router.get("/{run_id}", response_model=AgentRunDetail)
async def get_run(
    workspace_id: UUID, run_id: UUID, principal: PrincipalDep, session: TenantSession
) -> AgentRunDetail:
    return await service.get_detail(session, principal.user_id, workspace_id, run_id)


@router.get("/{run_id}/events", response_model=None)
async def run_events(
    workspace_id: UUID,
    run_id: UUID,
    request: Request,
    principal: PrincipalDep,
    after_seq: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[str | None, Header(alias="Last-Event-ID")] = None,
) -> StreamingResponse | list[AgentRunEvent]:
    """SSE (``Accept: text/event-stream``) or a JSON list of events after ``after_seq``."""
    factory = request.app.state.session_factory
    if last_event_id and last_event_id.isdigit():
        after_seq = max(after_seq, int(last_event_id))
    # Membership and ownership are checked before anything is streamed (404).
    async with tenant_transaction(factory, principal.user_id) as session:
        status, events = await service.list_events(
            session, principal.user_id, workspace_id, run_id, after_seq, _BATCH
        )
    if "text/event-stream" not in request.headers.get("accept", ""):
        return events
    poll = float(getattr(request.app.state, "agent_sse_poll_seconds", SSE_POLL_SECONDS))

    async def stream() -> AsyncIterator[str]:
        last = after_seq
        batch, state = events, status
        last_sent = time.monotonic()
        while True:
            for event in batch:
                last = event.seq
                last_sent = time.monotonic()
                yield _frame(event)
            if len(batch) >= _BATCH:
                batch = []
            elif state in TERMINAL_STATUSES:
                return
            else:
                if time.monotonic() - last_sent >= HEARTBEAT_SECONDS:
                    last_sent = time.monotonic()
                    yield HEARTBEAT
                await asyncio.sleep(poll)
                if await request.is_disconnected():
                    return
                batch = []
            async with tenant_transaction(factory, principal.user_id) as session:
                state, batch = await service.list_events(
                    session, principal.user_id, workspace_id, run_id, last, _BATCH
                )

    return StreamingResponse(stream(), media_type="text/event-stream", headers=SSE_HEADERS)


def _frame(event: AgentRunEvent) -> str:
    data = json.dumps(
        {"seq": event.seq, "type": event.type, "payload": event.payload}, separators=(",", ":")
    )
    return f"id: {event.seq}\nevent: {event.type}\ndata: {data}\n\n"


@router.post("/{run_id}/cancel", status_code=202, response_model=AgentRun)
async def cancel_run(
    workspace_id: UUID, run_id: UUID, request: Request, principal: PrincipalDep
) -> AgentRun:
    return await service.cancel_run(_api(request), principal.user_id, workspace_id, run_id)


@router.post("/{run_id}/retry", status_code=202, response_model=AgentRun)
async def retry_run(
    workspace_id: UUID, run_id: UUID, request: Request, principal: PrincipalDep
) -> AgentRun:
    return await service.retry_run(_api(request), principal.user_id, workspace_id, run_id)
