"""M4 agent runs, run events, tool invocations and changesets (migration 0006).

Query-only mappings. Writes use Core ``insert()``/``update()`` with explicit columns because
``devasya_app`` and ``devasya_worker`` hold column-level privileges.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, Integer, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from devasya_api.db.base import Base

_TS = DateTime(timezone=True)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column()
    user_id: Mapped[UUID] = mapped_column()
    conversation_id: Mapped[UUID | None] = mapped_column()
    source: Mapped[str] = mapped_column(Text, server_default=text("'web'"))
    workflow: Mapped[str] = mapped_column(Text, server_default=text("'delegate'"))
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    request: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'queued'"))
    current_step: Mapped[str | None] = mapped_column(Text)
    plan: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    summary: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    limits: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    error_code: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    thread_id: Mapped[str] = mapped_column(Text)
    checkpoint_id: Mapped[str | None] = mapped_column(Text)
    lease_owner: Mapped[str | None] = mapped_column(Text)
    lease_expires_at: Mapped[datetime | None] = mapped_column(_TS)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(_TS)
    resume_requested_at: Mapped[datetime | None] = mapped_column(_TS)
    deadline_at: Mapped[datetime | None] = mapped_column(_TS)
    started_at: Mapped[datetime | None] = mapped_column(_TS)
    waiting_since: Mapped[datetime | None] = mapped_column(_TS)
    completed_at: Mapped[datetime | None] = mapped_column(_TS)
    # M9 (migration 0008): ARQ queue that owns the run; NULL for runs created before M9.
    queue_name: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))


class AgentRunEvent(Base):
    __tablename__ = "agent_run_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[UUID] = mapped_column()
    workspace_id: Mapped[UUID] = mapped_column()
    user_id: Mapped[UUID] = mapped_column()
    seq: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))


class ToolInvocation(Base):
    __tablename__ = "tool_invocations"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column()
    user_id: Mapped[UUID] = mapped_column()
    run_id: Mapped[UUID | None] = mapped_column()
    mcp_token_id: Mapped[UUID | None] = mapped_column()
    mcp_connection_id: Mapped[UUID | None] = mapped_column()
    origin: Mapped[str] = mapped_column(Text)
    tool_name: Mapped[str] = mapped_column(Text)
    permission: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'started'"))
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    result_summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    error_code: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    changeset_id: Mapped[UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    completed_at: Mapped[datetime | None] = mapped_column(_TS)


class Changeset(Base):
    __tablename__ = "changesets"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column()
    page_id: Mapped[UUID | None] = mapped_column()
    agent_run_id: Mapped[UUID | None] = mapped_column()
    actor_user_id: Mapped[UUID] = mapped_column()
    origin: Mapped[str] = mapped_column(Text, server_default=text("'agent'"))
    operation_type: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'awaiting_approval'"))
    source_revision: Mapped[int | None] = mapped_column(BigInteger)
    resulting_revision: Mapped[int | None] = mapped_column(BigInteger)
    operations: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    inverse_operations: Mapped[list[Any] | None] = mapped_column(JSONB)
    preview: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    summary: Mapped[str] = mapped_column(Text, server_default=text("''"))
    conflict: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    reverts_changeset_id: Mapped[UUID | None] = mapped_column()
    reverted_by_changeset_id: Mapped[UUID | None] = mapped_column()
    decided_by: Mapped[UUID | None] = mapped_column()
    approved_at: Mapped[datetime | None] = mapped_column(_TS)
    rejected_at: Mapped[datetime | None] = mapped_column(_TS)
    applied_at: Mapped[datetime | None] = mapped_column(_TS)
    reverted_at: Mapped[datetime | None] = mapped_column(_TS)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))


class ChangesetEvent(Base):
    __tablename__ = "changeset_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    changeset_id: Mapped[UUID] = mapped_column()
    workspace_id: Mapped[UUID] = mapped_column()
    actor_user_id: Mapped[UUID] = mapped_column()
    event: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
