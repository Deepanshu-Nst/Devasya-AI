"""API side of agent runs (runs as ``devasya_app`` with the caller's identity).

``create_run`` is the one entry point for starting a run: the HTTP route and voice (M5, with
``source="voice"``) both call it. Everything here reads and writes through row level
security: a run that belongs to another user, or to a workspace the caller is not a member
of, is indistinguishable from a missing one (404).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.agents.limits import limits_from_settings
from devasya_api.agents.queue import AgentQueue
from devasya_api.agents.ratelimit import AgentRateLimiter
from devasya_api.ask.pipeline import tenant_transaction
from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError, ConflictError, NotFoundError
from devasya_api.db.models import AgentRun as AgentRunRow
from devasya_api.db.models import AgentRunEvent as EventRow
from devasya_api.db.models import AgentSubtask, Changeset, Page, ToolInvocation
from devasya_api.domain.agents import (
    ACTIVE_STATUSES,
    TERMINAL_STATUSES,
    AgentRun,
    AgentRunDetail,
    AgentRunEvent,
    AgentSubtaskView,
    PlanStep,
    RunChangeset,
    RunResult,
    RunSource,
    RunUsage,
    ToolCallView,
    Workflow,
)
from devasya_api.domain.roles import Permission
from devasya_api.domain.schemas import Paginated
from devasya_api.services import conversations
from devasya_api.services.access import require_permission
from devasya_api.services.pagination import decode_time_cursor, encode_cursor

logger = logging.getLogger("devasya_api.agents.service")

DETAIL_EVENT_LIMIT = 500
DETAIL_TOOL_CALL_LIMIT = 200


class AgentNotConfiguredError(AppError):
    code = "agent_not_configured"
    status_code = 503

    def __init__(self) -> None:
        super().__init__("The agent is not configured.")


class TooManyActiveRunsError(AppError):
    code = "too_many_active_runs"
    status_code = 429

    def __init__(self) -> None:
        super().__init__("Too many agent runs are active. Wait for one to finish.")


@dataclass(slots=True)
class AgentApi:
    """Dependencies of the API-side functions (built from ``app.state``)."""

    settings: Settings
    session_factory: async_sessionmaker[AsyncSession]
    queue: AgentQueue | None
    limiter: AgentRateLimiter | None
    llm_configured: bool

    @classmethod
    def from_state(cls, state: Any) -> AgentApi:
        settings: Settings = state.settings
        configured = (
            getattr(state, "llm_provider", None) is not None
            and (settings.agent_llm_model or settings.llm_model) is not None
        )
        return cls(
            settings=settings,
            session_factory=state.session_factory,
            queue=getattr(state, "agent_queue", None),
            limiter=getattr(state, "agent_rate_limiter", None),
            llm_configured=configured,
        )


@dataclass(frozen=True, slots=True)
class CreatedRun:
    run: AgentRun
    created: bool


# ------------------------------------------------------------------------------ mapping
def run_from_row(row: AgentRunRow) -> AgentRun:
    usage = {k: v for k, v in (row.usage or {}).items() if k in RunUsage.model_fields}
    try:
        result = RunResult.model_validate(row.result or {})
    except ValueError:
        result = RunResult()
    return AgentRun(
        id=row.id,
        workspace_id=row.workspace_id,
        conversation_id=row.conversation_id,
        source=row.source,
        workflow=row.workflow,
        context=dict(row.context or {}),
        request=row.request,
        status=row.status,
        current_step=row.current_step,
        plan=[PlanStep.model_validate(p) for p in (row.plan or [])],
        summary=row.summary,
        result=result,
        usage=RunUsage.model_validate(usage),
        limits=dict(row.limits or {}),
        error_code=row.error_code,
        created_at=row.created_at,
        updated_at=row.updated_at,
        started_at=row.started_at,
        completed_at=row.completed_at,
    )


def _event(row: EventRow) -> AgentRunEvent:
    return AgentRunEvent(
        seq=row.seq, type=row.type, payload=dict(row.payload or {}), created_at=row.created_at
    )


async def _owned_row(session: AsyncSession, workspace_id: UUID, run_id: UUID) -> AgentRunRow:
    """The run row under RLS (own runs only); 404 otherwise."""
    row = (
        await session.execute(
            select(AgentRunRow).where(
                AgentRunRow.id == run_id, AgentRunRow.workspace_id == workspace_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Run not found.")
    return row


async def _existing_by_key(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, key: str
) -> AgentRunRow | None:
    return (
        await session.execute(
            select(AgentRunRow).where(
                AgentRunRow.workspace_id == workspace_id,
                AgentRunRow.user_id == user_id,
                AgentRunRow.idempotency_key == key,
            )
        )
    ).scalar_one_or_none()


async def _require_page(session: AsyncSession, workspace_id: UUID, page_id: UUID) -> None:
    """The page exists in the workspace and is visible to the caller (RLS); else 404."""
    found = (
        await session.execute(
            select(Page.id).where(Page.id == page_id, Page.workspace_id == workspace_id)
        )
    ).scalar_one_or_none()
    if found is None:
        raise NotFoundError("Page not found.")


# ------------------------------------------------------------------------------ create
async def create_run(
    api: AgentApi,
    *,
    user_id: UUID,
    workspace_id: UUID,
    request: str,
    conversation_id: UUID | None = None,
    idempotency_key: str | None = None,
    source: RunSource = "web",
    workflow: Workflow = "delegate",
    page_id: UUID | None = None,
) -> CreatedRun:
    """Validate, rate limit, insert a ``queued`` run and enqueue it.

    A repeated ``idempotency_key`` returns the existing run (``created=False``) without
    counting against the rate limit. Redis being down does not fail the call: the run stays
    ``queued`` and the worker's sweeper enqueues it.

    ``workflow`` selects the orchestration graph (``delegate``: the M4 single agent);
    ``page_id`` (required for ``maintenance``) must be a page of the workspace the caller
    can read, and is stored in ``agent_runs.context``.
    """
    if workflow == "maintenance" and page_id is None:
        raise AppError(
            "The maintenance workflow needs a page_id.", code="invalid_request", status_code=422
        )
    context: dict[str, Any] = {"page_id": str(page_id)} if page_id is not None else {}
    async with tenant_transaction(api.session_factory, user_id) as session:
        await conversations.assert_can_ask(session, user_id, workspace_id, conversation_id)
        if page_id is not None:
            await _require_page(session, workspace_id, page_id)
        if idempotency_key is not None:
            existing = await _existing_by_key(session, user_id, workspace_id, idempotency_key)
            if existing is not None:
                return CreatedRun(run_from_row(existing), created=False)
    if not api.settings.agent_enabled or not api.llm_configured:
        raise AgentNotConfiguredError
    if api.limiter is not None:
        await api.limiter.check(user_id, api.settings.agent_rate_limit_per_minute)

    run_id = uuid4()
    limits = limits_from_settings(api.settings)
    try:
        async with tenant_transaction(api.session_factory, user_id) as session:
            active = (
                await session.execute(
                    select(func.count())
                    .select_from(AgentRunRow)
                    .where(AgentRunRow.user_id == user_id, AgentRunRow.status.in_(ACTIVE_STATUSES))
                )
            ).scalar_one()
            if active >= api.settings.agent_max_active_runs_per_user:
                raise TooManyActiveRunsError
            await session.execute(
                insert(AgentRunRow).values(
                    id=run_id,
                    workspace_id=workspace_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    source=source,
                    workflow=workflow,
                    context=context,
                    request=request,
                    idempotency_key=idempotency_key,
                    limits=limits.model_dump(),
                    thread_id=str(run_id),
                    deadline_at=datetime.now(UTC) + timedelta(seconds=limits.timeout_seconds),
                    queue_name=api.settings.agent_queue_name,
                )
            )
            row = await _owned_row(session, workspace_id, run_id)
            run = run_from_row(row)
    except IntegrityError:
        # Concurrent submit with the same idempotency key: the other request won.
        if idempotency_key is None:
            raise
        async with tenant_transaction(api.session_factory, user_id) as session:
            existing = await _existing_by_key(session, user_id, workspace_id, idempotency_key)
        if existing is None:
            raise
        return CreatedRun(run_from_row(existing), created=False)
    if api.queue is not None:
        await api.queue.enqueue(run_id, 0)
    return CreatedRun(run, created=True)


# ------------------------------------------------------------------------------ reads
async def list_runs(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, limit: int, cursor: str | None
) -> Paginated[AgentRun]:
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    stmt = select(AgentRunRow).where(
        AgentRunRow.workspace_id == workspace_id, AgentRunRow.user_id == user_id
    )
    if cursor:
        ts, row_id = decode_time_cursor(cursor)
        stmt = stmt.where(
            (AgentRunRow.created_at < ts)
            | ((AgentRunRow.created_at == ts) & (AgentRunRow.id < row_id))
        )
    rows = (
        (
            await session.execute(
                stmt.order_by(AgentRunRow.created_at.desc(), AgentRunRow.id.desc()).limit(limit + 1)
            )
        )
        .scalars()
        .all()
    )
    page = rows[:limit]
    next_cursor = encode_cursor(page[-1].created_at, page[-1].id) if len(rows) > limit else None
    return Paginated(items=[run_from_row(r) for r in page], next_cursor=next_cursor)


async def get_run(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, run_id: UUID
) -> AgentRun:
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    return run_from_row(await _owned_row(session, workspace_id, run_id))


async def list_events(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    run_id: UUID,
    after_seq: int,
    limit: int = DETAIL_EVENT_LIMIT,
) -> tuple[str, list[AgentRunEvent]]:
    """``(status, events)``. The status is read first, so when it is terminal the events that
    follow are complete (terminal events are appended before the status changes)."""
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    row = await _owned_row(session, workspace_id, run_id)
    events = (
        (
            await session.execute(
                select(EventRow)
                .where(EventRow.run_id == run_id, EventRow.seq > after_seq)
                .order_by(EventRow.seq)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return row.status, [_event(e) for e in events]


async def get_detail(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, run_id: UUID
) -> AgentRunDetail:
    run = await get_run(session, user_id, workspace_id, run_id)
    _, events = await list_events(session, user_id, workspace_id, run_id, 0)
    calls = (
        (
            await session.execute(
                select(ToolInvocation)
                .where(ToolInvocation.run_id == run_id, ToolInvocation.workspace_id == workspace_id)
                .order_by(ToolInvocation.created_at, ToolInvocation.id)
                .limit(DETAIL_TOOL_CALL_LIMIT)
            )
        )
        .scalars()
        .all()
    )
    changesets = (
        (
            await session.execute(
                select(Changeset)
                .where(Changeset.agent_run_id == run_id, Changeset.workspace_id == workspace_id)
                .order_by(Changeset.created_at, Changeset.id)
            )
        )
        .scalars()
        .all()
    )
    page_ids = {c.page_id for c in changesets if c.page_id is not None}
    titles: dict[UUID, str] = {}
    if page_ids:
        titles = {
            pid: title
            for pid, title in (
                await session.execute(select(Page.id, Page.title).where(Page.id.in_(page_ids)))
            ).all()
        }
    subtasks = (
        (
            await session.execute(
                select(AgentSubtask)
                .where(AgentSubtask.run_id == run_id, AgentSubtask.workspace_id == workspace_id)
                .order_by(AgentSubtask.created_at, AgentSubtask.id)
            )
        )
        .scalars()
        .all()
    )
    return AgentRunDetail(
        run=run,
        events=events,
        subtasks=[
            AgentSubtaskView(
                id=t.id,
                key=t.key,
                agent=t.agent,
                title=t.title,
                depends_on=list(t.depends_on or []),
                status=t.status,
                attempts=t.attempts,
                error_code=t.error_code,
                output=dict(t.output or {}),
                started_at=t.started_at,
                completed_at=t.completed_at,
            )
            for t in subtasks
        ],
        tool_calls=[
            ToolCallView(
                id=c.id,
                tool_name=c.tool_name,
                origin=c.origin,
                permission=c.permission,
                status=c.status,
                error_code=c.error_code,
                duration_ms=c.duration_ms,
                changeset_id=c.changeset_id,
                created_at=c.created_at,
            )
            for c in calls
        ],
        changesets=[
            RunChangeset(
                id=c.id,
                workspace_id=c.workspace_id,
                page_id=c.page_id,
                page_title=titles.get(c.page_id) if c.page_id else None,
                agent_run_id=c.agent_run_id,
                origin=c.origin,
                operation_type=c.operation_type,
                status=c.status,
                summary=c.summary,
                error_code=c.error_code,
                reverts_changeset_id=c.reverts_changeset_id,
                reverted_by_changeset_id=c.reverted_by_changeset_id,
                created_at=c.created_at,
                approved_at=c.approved_at,
                applied_at=c.applied_at,
                reverted_at=c.reverted_at,
            )
            for c in changesets
        ],
    )


# ------------------------------------------------------------------------------ control
async def cancel_run(api: AgentApi, user_id: UUID, workspace_id: UUID, run_id: UUID) -> AgentRun:
    """Request cancellation. The worker checks the flag between nodes and inside long
    tool calls; a run waiting for approval is picked up through a resume job."""
    async with tenant_transaction(api.session_factory, user_id) as session:
        await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
        row = await _owned_row(session, workspace_id, run_id)
        if row.status in TERMINAL_STATUSES:
            raise ConflictError("The run has already finished.", code="run_finished")
        await session.execute(
            update(AgentRunRow)
            .where(AgentRunRow.id == run_id, AgentRunRow.cancel_requested_at.is_(None))
            .values(cancel_requested_at=func.now())
        )
        run = run_from_row(await _owned_row(session, workspace_id, run_id))
    if api.queue is not None:
        await api.queue.on_run_decided(run_id)
    return run


async def retry_run(api: AgentApi, user_id: UUID, workspace_id: UUID, run_id: UUID) -> AgentRun:
    """Resume a ``failed`` run from its last checkpoint (fresh budget window and deadline)."""
    async with tenant_transaction(api.session_factory, user_id) as session:
        await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
        row = await _owned_row(session, workspace_id, run_id)
        if row.status != "failed":
            raise ConflictError("Only a failed run can be retried.", code="run_not_failed")
        if not api.settings.agent_enabled or not api.llm_configured:
            raise AgentNotConfiguredError
        await session.execute(
            update(AgentRunRow)
            .where(AgentRunRow.id == run_id, AgentRunRow.status == "failed")
            # A retry adopts the run into this API's queue (also legacy runs without one).
            .values(resume_requested_at=func.now(), queue_name=api.settings.agent_queue_name)
        )
        run = run_from_row(await _owned_row(session, workspace_id, run_id))
    if api.queue is not None:
        await api.queue.on_run_decided(run_id)
    return run
