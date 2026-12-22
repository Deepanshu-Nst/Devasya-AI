"""Ports to services owned by other modules (agent runs, changesets).

Voice codes against these protocols; concrete adapters are resolved from
``app.state.voice_agent_port`` / ``app.state.voice_changeset_port`` (tests and the real wiring
both go through that seam). When absent, DELEGATE turns answer ``agent_not_configured``.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import UUID

from fastapi import FastAPI

from devasya_api.agents import service as agent_service
from devasya_api.ask.pipeline import tenant_transaction
from devasya_api.core.errors import AppError
from devasya_api.services.changesets import ChangesetService, build_changeset_service

TERMINAL_RUN_STATUSES = frozenset({"completed", "failed", "cancelled"})


@dataclass(frozen=True, slots=True)
class RunRef:
    run_id: UUID
    status: str


@dataclass(frozen=True, slots=True)
class RunEventView:
    seq: int
    type: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ChangesetBrief:
    changeset_id: UUID
    summary: str
    spoken_summary: str
    status: str


class AgentPort(Protocol):
    async def create_run(
        self, *, user_id: UUID, workspace_id: UUID, request: str, conversation_id: UUID | None
    ) -> RunRef:
        """Create a run with ``source="voice"``. Raises ``AppError`` subclasses on rejection."""
        ...

    def events(
        self, *, user_id: UUID, workspace_id: UUID, run_id: UUID
    ) -> AsyncIterator[RunEventView]:
        """Yield the run's events in order until the run reaches a terminal status."""
        ...

    async def cancel(self, *, user_id: UUID, workspace_id: UUID, run_id: UUID) -> None: ...


class ChangesetPort(Protocol):
    async def brief(
        self, *, user_id: UUID, workspace_id: UUID, changeset_id: UUID
    ) -> ChangesetBrief | None: ...

    async def approve(self, *, user_id: UUID, workspace_id: UUID, changeset_id: UUID) -> str:
        """Approve (= apply) through the changeset service; returns the resulting status."""
        ...

    async def reject(self, *, user_id: UUID, workspace_id: UUID, changeset_id: UUID) -> str: ...


# ------------------------------------------------------------------------------ real adapters
MAX_SPOKEN_SUMMARY_CHARS = 240


class ServiceAgentPort:
    """``AgentPort`` over ``devasya_api.agents.service`` (the same code as the HTTP endpoints).

    Built from ``app.state`` on every call, so a test or deployment that swaps the LLM, queue
    or settings is honoured. Runs are created with ``source="voice"`` and run as the session
    user under RLS; events are read by ``seq`` (the SSE endpoint's source).
    """

    poll_seconds = 0.5

    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def _api(self) -> agent_service.AgentApi:
        return agent_service.AgentApi.from_state(self._app.state)

    async def create_run(
        self, *, user_id: UUID, workspace_id: UUID, request: str, conversation_id: UUID | None
    ) -> RunRef:
        created = await agent_service.create_run(
            self._api(),
            user_id=user_id,
            workspace_id=workspace_id,
            request=request[:4000],
            conversation_id=conversation_id,
            source="voice",
        )
        return RunRef(created.run.id, created.run.status)

    async def events(
        self, *, user_id: UUID, workspace_id: UUID, run_id: UUID
    ) -> AsyncIterator[RunEventView]:
        after = 0
        factory = self._app.state.session_factory
        while True:
            async with tenant_transaction(factory, user_id) as session:
                status, events = await agent_service.list_events(
                    session, user_id, workspace_id, run_id, after
                )
            for event in events:
                after = event.seq
                yield RunEventView(event.seq, event.type, dict(event.payload))
            if status in TERMINAL_RUN_STATUSES and not events:
                return
            await asyncio.sleep(self.poll_seconds if not events else 0)

    async def cancel(self, *, user_id: UUID, workspace_id: UUID, run_id: UUID) -> None:
        try:
            await agent_service.cancel_run(self._api(), user_id, workspace_id, run_id)
        except AppError as exc:
            if exc.code != "run_finished":
                raise


class ServiceChangesetPort:
    """``ChangesetPort`` over the W2 ``ChangesetService``; calls run as the session user."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def _service(self) -> ChangesetService:
        state = self._app.state
        service: ChangesetService | None = getattr(state, "changeset_service", None)
        if service is None:
            service = build_changeset_service(state)
            state.changeset_service = service
        return service

    async def brief(
        self, *, user_id: UUID, workspace_id: UUID, changeset_id: UUID
    ) -> ChangesetBrief | None:
        try:
            detail = await self._service().get(user_id, workspace_id, changeset_id)
        except AppError:
            return None
        changed = sum(1 for d in detail.preview.diff if d.kind != "unchanged")
        title = detail.page_title or detail.preview.page_title
        summary = detail.summary.strip()[:MAX_SPOKEN_SUMMARY_CHARS]
        where = f" on the page {title}" if title else ""
        extent = f" It touches {changed} block{'s' if changed != 1 else ''}." if changed else ""
        return ChangesetBrief(
            changeset_id,
            summary,
            f"I prepared a change{where}: {summary}.{extent}".replace("..", "."),
            detail.status,
        )

    async def approve(self, *, user_id: UUID, workspace_id: UUID, changeset_id: UUID) -> str:
        return str((await self._service().approve(user_id, workspace_id, changeset_id)).status)

    async def reject(self, *, user_id: UUID, workspace_id: UUID, changeset_id: UUID) -> str:
        return str((await self._service().reject(user_id, workspace_id, changeset_id)).status)
