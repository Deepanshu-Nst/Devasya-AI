"""Run lifecycle SQL, executed as the restricted ``devasya_worker`` role.

Every state change after the claim is conditional on ``lease_owner = :owner`` (fencing): a
worker that lost its lease can no longer change the run. The worker has no access to tenant
content; it reads and updates ``agent_runs``, appends ``agent_run_events`` and reads
changeset *status* columns only (migration 0006 grants).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Text, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.safety.events import Category, Severity, Source, record_security_event

logger = logging.getLogger("devasya_api.agents.store")

SessionFactory = async_sessionmaker[AsyncSession]

# Changesets in these states still need a human decision (or a retry of the apply).
PENDING_CHANGESET_STATUSES = ("draft", "awaiting_approval", "approved")
MAX_CLAIM_ATTEMPTS = 10
EVENT_PAYLOAD_LIMIT = 12_000


@dataclass(frozen=True, slots=True)
class ClaimedRun:
    """The row a worker owns after a successful claim."""

    id: UUID
    workspace_id: UUID
    user_id: UUID
    conversation_id: UUID | None
    source: str
    request: str
    thread_id: str
    previous_status: str
    status: str
    attempts: int
    plan: list[dict[str, Any]]
    usage: dict[str, Any]
    limits: dict[str, Any]
    deadline_at: datetime | None
    cancel_requested_at: datetime | None
    owner: str
    # M6: orchestration graph (``delegate`` = the M4 single-agent graph) and its inputs.
    workflow: str = "delegate"
    context: dict[str, Any] = field(default_factory=dict)


_COLUMNS = (
    "r.id, r.workspace_id, r.user_id, r.conversation_id, r.source, r.request, r.thread_id, "
    "r.status, r.attempts, r.plan, r.usage, r.limits, r.deadline_at, r.cancel_requested_at, "
    "r.workflow, r.context"
)

CLAIMABLE = """
       (r.status = 'queued' AND (r.lease_expires_at IS NULL OR r.lease_expires_at < now()))
    OR (r.status IN ('planning', 'running') AND r.lease_expires_at < now())
    OR (r.status = 'failed' AND r.resume_requested_at IS NOT NULL
        AND r.lease_owner IS NULL)
    OR (r.status = 'waiting_approval' AND (
            r.resume_requested_at IS NOT NULL
            OR r.cancel_requested_at IS NOT NULL
            OR (r.waiting_since > now() - make_interval(hours => :ttl_hours)
                AND NOT EXISTS (
                    SELECT 1 FROM changesets c
                    WHERE c.agent_run_id = r.id
                      AND c.status IN ('draft', 'awaiting_approval', 'approved')))))
"""

# One conditional UPDATE claims a run. ``prev`` holds the row lock taken first so the
# previous status can be reported (a failed run being retried gets a fresh budget window
# and deadline).
_CLAIM_TEMPLATE = """
    WITH prev AS (SELECT id, status AS prev_status FROM agent_runs WHERE id = :id FOR UPDATE)
    UPDATE agent_runs r SET
        lease_owner = :owner,
        lease_expires_at = now() + make_interval(secs => CAST(:lease AS double precision)),
        attempts = r.attempts + 1,
        status = CASE WHEN r.status = 'queued' THEN 'planning'
                      WHEN r.status IN ('waiting_approval', 'failed') THEN 'running'
                      ELSE r.status END,
        started_at = COALESCE(r.started_at, now()),
        resume_requested_at = NULL,
        waiting_since = NULL,
        error_code = CASE WHEN r.status = 'failed' THEN NULL ELSE r.error_code END,
        completed_at = CASE WHEN r.status = 'failed' THEN NULL ELSE r.completed_at END,
        deadline_at = CASE WHEN r.status = 'failed'
            THEN now() + make_interval(secs => CAST(:timeout AS double precision))
            -- M9: time spent waiting for a human decision does not count against the run's
            -- deadline, and a resumed run always gets at least :resume_min seconds.
            WHEN r.status = 'waiting_approval' AND r.deadline_at IS NOT NULL THEN GREATEST(
                r.deadline_at + GREATEST(now() - COALESCE(r.waiting_since, now()), interval '0'),
                now() + make_interval(secs => CAST(:resume_min AS double precision)))
            ELSE r.deadline_at END,
        usage = CASE WHEN r.status = 'failed'
            THEN jsonb_set(r.usage - 'window_start', '{window_start}', r.usage - 'window_start')
            ELSE r.usage END
    FROM prev
    WHERE r.id = prev.id AND (@CLAIMABLE@) @QUEUE@
    RETURNING @COLUMNS@, prev.prev_status
"""
# M9: a store bound to a queue only claims, sweeps and expires runs stamped with that queue
# (``agent_runs.queue_name``). Runs from other queues/environments, and legacy runs without a
# queue, are never touched by it.
_QUEUE_FILTER = "AND r.queue_name = :queue"


def _claim_sql(scoped: bool) -> Any:
    return text(
        _CLAIM_TEMPLATE.replace("@CLAIMABLE@", CLAIMABLE)
        .replace("@COLUMNS@", _COLUMNS)
        .replace("@QUEUE@", _QUEUE_FILTER if scoped else "")
    )


_CLAIM_SQL = _claim_sql(False)
_CLAIM_SQL_SCOPED = _claim_sql(True)

_RENEW = text(
    """
    UPDATE agent_runs SET
        lease_expires_at = now() + make_interval(secs => CAST(:lease AS double precision))
    WHERE id = :id AND lease_owner = :owner AND status IN ('planning', 'running')
    RETURNING cancel_requested_at, deadline_at
    """
)

_SET_STATUS = text(
    """
    UPDATE agent_runs SET status = :status,
        current_step = COALESCE(:step, current_step)
    WHERE id = :id AND lease_owner = :owner AND status IN ('planning', 'running')
    RETURNING id
    """
)

_PROGRESS = text(
    """
    UPDATE agent_runs SET
        plan = COALESCE(CAST(:plan AS jsonb), plan),
        usage = CASE WHEN CAST(:usage AS jsonb) IS NULL THEN usage
                     ELSE CAST(:usage AS jsonb)
                          || jsonb_build_object('window_start', COALESCE(usage->'window_start',
                                                                          '{}'::jsonb)) END,
        current_step = COALESCE(:step, current_step)
    WHERE id = :id AND lease_owner = :owner
    RETURNING id
    """
)

_FINISH = text(
    """
    UPDATE agent_runs SET
        status = :status,
        summary = COALESCE(:summary, summary),
        result = COALESCE(CAST(:result AS jsonb), result),
        usage = COALESCE(CAST(:usage AS jsonb)
                         || jsonb_build_object('window_start', COALESCE(usage->'window_start',
                                                                         '{}'::jsonb)), usage),
        error_code = :error_code,
        current_step = NULL,
        completed_at = now(),
        lease_owner = NULL, lease_expires_at = NULL, waiting_since = NULL
    WHERE id = :id AND lease_owner = :owner
    RETURNING id
    """
)

_WAIT = text(
    """
    UPDATE agent_runs SET status = 'waiting_approval', waiting_since = now(),
        resume_requested_at = NULL, lease_owner = NULL, lease_expires_at = NULL,
        usage = COALESCE(CAST(:usage AS jsonb)
                         || jsonb_build_object('window_start', COALESCE(usage->'window_start',
                                                                         '{}'::jsonb)), usage),
        plan = COALESCE(CAST(:plan AS jsonb), plan)
    WHERE id = :id AND lease_owner = :owner
    RETURNING id
    """
)

_INSERT_EVENT = text(
    """
    INSERT INTO agent_run_events (run_id, workspace_id, user_id, seq, type, payload)
    SELECT :run_id, :workspace_id, :user_id, COALESCE(MAX(seq), 0) + 1, :type,
           CAST(:payload AS jsonb)
    FROM agent_run_events WHERE run_id = :run_id
    RETURNING seq
    """
)

_RELEASE = text(
    """
    UPDATE agent_runs SET lease_expires_at = now()
    WHERE id = :id AND lease_owner = :owner AND status IN ('planning', 'running')
    """
)

_RUN_CONTROL = text(
    "SELECT status, cancel_requested_at, lease_owner, deadline_at, thread_id, user_id, "
    "workspace_id FROM agent_runs WHERE id = :id"
)

_PENDING = text(
    """
    SELECT id, status FROM changesets
    WHERE agent_run_id = :run_id AND id = ANY(:ids)
    """
).bindparams(bindparam("ids", type_=ARRAY(PG_UUID(as_uuid=True))))

_MARK_TOOLS_CANCELLED = text(
    """
    UPDATE tool_invocations SET status = 'cancelled', error_code = 'run_ended',
        completed_at = now()
    WHERE run_id = :run_id AND status = 'started'
    """
)

_SWEEP_TEMPLATE = f"""
    SELECT r.id, r.attempts FROM agent_runs r
    WHERE ({CLAIMABLE})
      AND (r.status <> 'queued' OR r.created_at < now() - interval '3 seconds')
      @QUEUE@
    ORDER BY r.created_at
    LIMIT :batch
    """  # noqa: S608 - constant fragment
_SWEEP = text(_SWEEP_TEMPLATE.replace("@QUEUE@", ""))
_SWEEP_SCOPED = text(_SWEEP_TEMPLATE.replace("@QUEUE@", _QUEUE_FILTER))

_FAIL_EXHAUSTED_TEMPLATE = """
    UPDATE agent_runs r SET status = 'failed', error_code = 'worker_crashed',
        completed_at = now(), lease_owner = NULL, lease_expires_at = NULL
    WHERE r.status IN ('queued', 'planning', 'running') AND r.lease_expires_at < now()
      AND r.attempts >= :max_attempts @QUEUE@
    RETURNING r.id, r.workspace_id, r.user_id
    """
_FAIL_EXHAUSTED = text(_FAIL_EXHAUSTED_TEMPLATE.replace("@QUEUE@", ""))
_FAIL_EXHAUSTED_SCOPED = text(_FAIL_EXHAUSTED_TEMPLATE.replace("@QUEUE@", _QUEUE_FILTER))

# M9: a queued run nobody started within the policy window is failed instead of being started
# hours or days after the user asked (only for the store's own queue).
_EXPIRE_QUEUED = text(
    """
    UPDATE agent_runs r SET status = 'failed', error_code = 'expired',
        completed_at = now(), lease_owner = NULL, lease_expires_at = NULL
    WHERE r.status = 'queued' AND r.queue_name = :queue
      AND r.created_at < now() - make_interval(hours => :max_age_hours)
    RETURNING r.id, r.workspace_id, r.user_id
    """
)


# ------------------------------------------------------------------ M6 subtasks (migration 0007)
_INSERT_SUBTASK = text(
    """
    INSERT INTO agent_subtasks (run_id, workspace_id, user_id, key, agent, title, depends_on,
        input)
    VALUES (:run_id, :workspace_id, :user_id, :key, :agent, :title, :depends_on,
        CAST(:input AS jsonb))
    ON CONFLICT (run_id, key) DO NOTHING
    """
).bindparams(bindparam("depends_on", type_=ARRAY(Text())))

# Fenced by the run lease: a worker that lost the run cannot change its subtasks.
_LEASED = "AND EXISTS (SELECT 1 FROM agent_runs r WHERE r.id = :run_id AND r.lease_owner = :owner)"

_START_SUBTASK = text(
    f"""
    UPDATE agent_subtasks SET status = 'running', attempts = attempts + 1,
        started_at = COALESCE(started_at, now()), completed_at = NULL, error_code = NULL
    WHERE run_id = :run_id AND key = :key {_LEASED}
    RETURNING attempts
    """  # noqa: S608 - constant fragment
)

_FINISH_SUBTASK = text(
    f"""
    UPDATE agent_subtasks SET status = :status, output = CAST(:output AS jsonb),
        error_code = :error_code, completed_at = now()
    WHERE run_id = :run_id AND key = :key {_LEASED}
    RETURNING id
    """  # noqa: S608 - constant fragment
)

_RESET_SUBTASKS = text(
    f"""
    UPDATE agent_subtasks SET status = 'pending', error_code = NULL, completed_at = NULL
    WHERE run_id = :run_id AND key = ANY(:keys) {_LEASED}
    """  # noqa: S608 - constant fragment
).bindparams(bindparam("keys", type_=ARRAY(Text())))

_CLOSE_SUBTASKS = text(
    """
    UPDATE agent_subtasks SET status = :status, error_code = :error_code, completed_at = now()
    WHERE run_id = :run_id AND status IN ('pending', 'running')
    """
)

SUBTASK_OUTPUT_LIMIT = 60_000


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, default=str, separators=(",", ":"))


class RunStore:
    """Thin async wrapper over the SQL above. One short transaction per call."""

    def __init__(
        self,
        sessions: SessionFactory,
        *,
        lease_seconds: int,
        approval_ttl_hours: int,
        queue_name: str | None = None,
        resume_min_seconds: float = 60.0,
        queued_max_age_hours: int = 24,
    ):
        self._sessions = sessions
        self.lease_seconds = lease_seconds
        self._ttl_hours = approval_ttl_hours
        # None = unscoped (tests and evaluation harnesses that own their database).
        self.queue_name = queue_name
        self._resume_min = float(resume_min_seconds)
        self._queued_max_age_hours = int(queued_max_age_hours)

    def _scope(self) -> dict[str, Any]:
        return {} if self.queue_name is None else {"queue": self.queue_name}

    async def claim(self, run_id: UUID, owner: str, *, timeout_seconds: float) -> ClaimedRun | None:
        async with self._sessions() as session, session.begin():
            row = (
                (
                    await session.execute(
                        _CLAIM_SQL if self.queue_name is None else _CLAIM_SQL_SCOPED,
                        {
                            "id": run_id,
                            "owner": owner,
                            "lease": float(self.lease_seconds),
                            "timeout": float(timeout_seconds),
                            "ttl_hours": self._ttl_hours,
                            "resume_min": self._resume_min,
                            **self._scope(),
                        },
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return ClaimedRun(
            id=row["id"],
            workspace_id=row["workspace_id"],
            user_id=row["user_id"],
            conversation_id=row["conversation_id"],
            source=row["source"],
            request=row["request"],
            thread_id=row["thread_id"],
            previous_status=row["prev_status"],
            status=row["status"],
            attempts=row["attempts"],
            plan=list(row["plan"] or []),
            usage=dict(row["usage"] or {}),
            limits=dict(row["limits"] or {}),
            deadline_at=row["deadline_at"],
            cancel_requested_at=row["cancel_requested_at"],
            owner=owner,
            workflow=row["workflow"],
            context=dict(row["context"] or {}),
        )

    async def renew(self, run_id: UUID, owner: str) -> tuple[bool, bool, datetime | None]:
        """Extend the lease. Returns ``(still_owner, cancel_requested, deadline_at)``."""
        async with self._sessions() as session, session.begin():
            row = (
                (
                    await session.execute(
                        _RENEW, {"id": run_id, "owner": owner, "lease": float(self.lease_seconds)}
                    )
                )
                .mappings()
                .first()
            )
        if row is None:
            return False, False, None
        return True, row["cancel_requested_at"] is not None, row["deadline_at"]

    async def release(self, run_id: UUID, owner: str) -> None:
        """Expire our lease now (graceful shutdown) so another worker can resume."""
        async with self._sessions() as session, session.begin():
            await session.execute(_RELEASE, {"id": run_id, "owner": owner})

    async def control(self, run_id: UUID) -> dict[str, Any] | None:
        async with self._sessions() as session, session.begin():
            row = (await session.execute(_RUN_CONTROL, {"id": run_id})).mappings().first()
        return None if row is None else dict(row)

    async def set_status(
        self, run_id: UUID, owner: str, status: str, step: str | None = None
    ) -> bool:
        async with self._sessions() as session, session.begin():
            row = (
                await session.execute(
                    _SET_STATUS,
                    {"id": run_id, "owner": owner, "status": status, "step": step},
                )
            ).first()
        return row is not None

    async def progress(
        self,
        run_id: UUID,
        owner: str,
        *,
        plan: list[dict[str, Any]] | None = None,
        usage: dict[str, int] | None = None,
        step: str | None = None,
    ) -> bool:
        async with self._sessions() as session, session.begin():
            row = (
                await session.execute(
                    _PROGRESS,
                    {
                        "id": run_id,
                        "owner": owner,
                        "plan": _json(plan),
                        "usage": _json(usage),
                        "step": step[:200] if step else None,
                    },
                )
            ).first()
        return row is not None

    async def finish(
        self,
        run_id: UUID,
        owner: str,
        status: str,
        *,
        summary: str | None = None,
        result: dict[str, Any] | None = None,
        usage: dict[str, int] | None = None,
        error_code: str | None = None,
    ) -> bool:
        async with self._sessions() as session, session.begin():
            row = (
                await session.execute(
                    _FINISH,
                    {
                        "id": run_id,
                        "owner": owner,
                        "status": status,
                        "summary": summary[:8000] if summary else None,
                        "result": _json(result),
                        "usage": _json(usage),
                        "error_code": error_code,
                    },
                )
            ).first()
            if row is not None:
                await session.execute(_MARK_TOOLS_CANCELLED, {"run_id": run_id})
        return row is not None

    async def wait_for_approval(
        self,
        run_id: UUID,
        owner: str,
        *,
        usage: dict[str, int] | None,
        plan: list[dict[str, Any]] | None,
    ) -> bool:
        async with self._sessions() as session, session.begin():
            row = (
                await session.execute(
                    _WAIT,
                    {"id": run_id, "owner": owner, "usage": _json(usage), "plan": _json(plan)},
                )
            ).first()
        return row is not None

    async def append_event(
        self,
        run_id: UUID,
        workspace_id: UUID,
        user_id: UUID,
        event_type: str,
        payload: dict[str, Any],
    ) -> int:
        """Append one event; ``seq`` is monotonic per run (unique constraint + retry)."""
        body = _json(payload) or "{}"
        if len(body) > EVENT_PAYLOAD_LIMIT:
            body = json.dumps({"truncated": True})
        for attempt in range(4):
            try:
                async with self._sessions() as session, session.begin():
                    seq = (
                        await session.execute(
                            _INSERT_EVENT,
                            {
                                "run_id": run_id,
                                "workspace_id": workspace_id,
                                "user_id": user_id,
                                "type": event_type,
                                "payload": body,
                            },
                        )
                    ).scalar_one()
                    return int(seq)
            except IntegrityError:
                if attempt == 3:
                    raise
        raise RuntimeError("unreachable")  # pragma: no cover

    async def changeset_statuses(self, run_id: UUID, ids: list[UUID]) -> dict[UUID, str]:
        if not ids:
            return {}
        async with self._sessions() as session, session.begin():
            rows = (
                await session.execute(
                    _PENDING,
                    {"run_id": run_id, "ids": ids},
                )
            ).all()
        return {row[0]: row[1] for row in rows}

    async def sweep_candidates(self, batch: int = 50) -> list[tuple[UUID, int]]:
        async with self._sessions() as session, session.begin():
            rows = (
                await session.execute(
                    _SWEEP if self.queue_name is None else _SWEEP_SCOPED,
                    {"batch": batch, "ttl_hours": self._ttl_hours, **self._scope()},
                )
            ).all()
        return [(row[0], int(row[1])) for row in rows]

    async def fail_exhausted(self) -> list[tuple[UUID, UUID, UUID]]:
        """Runs whose worker crashed ``MAX_CLAIM_ATTEMPTS`` times become ``failed``."""
        async with self._sessions() as session, session.begin():
            rows = (
                await session.execute(
                    _FAIL_EXHAUSTED if self.queue_name is None else _FAIL_EXHAUSTED_SCOPED,
                    {"max_attempts": MAX_CLAIM_ATTEMPTS, **self._scope()},
                )
            ).all()
        return [(row[0], row[1], row[2]) for row in rows]

    async def expire_queued(self) -> list[tuple[UUID, UUID, UUID]]:
        """Fail queued runs of this store's queue that waited longer than the policy allows.

        Unscoped stores (no queue) never expire anything: they cannot tell whose runs they are.
        """
        if self.queue_name is None:
            return []
        async with self._sessions() as session, session.begin():
            rows = (
                await session.execute(
                    _EXPIRE_QUEUED,
                    {"queue": self.queue_name, "max_age_hours": self._queued_max_age_hours},
                )
            ).all()
        return [(row[0], row[1], row[2]) for row in rows]

    # ------------------------------------------------------------------ M6 subtasks
    async def add_subtasks(self, run: ClaimedRun, subtasks: list[dict[str, Any]]) -> None:
        """Insert planned subtasks in plan order (idempotent per ``(run_id, key)``: a re-run
        node after a crash does not duplicate them)."""
        # One transaction per row: ``created_at`` (now()) then preserves the plan order.
        for task in subtasks:
            async with self._sessions() as session, session.begin():
                await session.execute(
                    _INSERT_SUBTASK,
                    {
                        "run_id": run.id,
                        "workspace_id": run.workspace_id,
                        "user_id": run.user_id,
                        "key": task["key"],
                        "agent": task["agent"],
                        "title": str(task["title"])[:200],
                        "depends_on": list(task.get("depends_on", [])),
                        "input": _json(task.get("inputs") or {}),
                    },
                )

    async def start_subtask(self, run_id: UUID, owner: str, key: str) -> int | None:
        """Mark a subtask running; returns its attempt number (``None``: lease lost)."""
        async with self._sessions() as session, session.begin():
            row = (
                await session.execute(
                    _START_SUBTASK, {"run_id": run_id, "owner": owner, "key": key}
                )
            ).first()
        return None if row is None else int(row[0])

    async def finish_subtask(
        self,
        run_id: UUID,
        owner: str,
        key: str,
        status: str,
        *,
        output: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> bool:
        body = _json(output or {}) or "{}"
        if len(body) > SUBTASK_OUTPUT_LIMIT:
            body = json.dumps({"truncated": True})
        async with self._sessions() as session, session.begin():
            row = (
                await session.execute(
                    _FINISH_SUBTASK,
                    {
                        "run_id": run_id,
                        "owner": owner,
                        "key": key,
                        "status": status,
                        "output": body,
                        "error_code": error_code[:64] if error_code else None,
                    },
                )
            ).first()
        return row is not None

    async def reset_subtasks(self, run_id: UUID, owner: str, keys: list[str]) -> None:
        if not keys:
            return
        async with self._sessions() as session, session.begin():
            await session.execute(_RESET_SUBTASKS, {"run_id": run_id, "owner": owner, "keys": keys})

    async def close_subtasks(self, run_id: UUID, status: str, error_code: str | None) -> None:
        """Subtasks still pending or running when the run ends (cancel / failure)."""
        async with self._sessions() as session, session.begin():
            await session.execute(
                _CLOSE_SUBTASKS, {"run_id": run_id, "status": status, "error_code": error_code}
            )

    async def record_security_event(
        self,
        run: ClaimedRun,
        *,
        category: Category,
        severity: Severity,
        detector: str,
        details: dict[str, Any],
        source: Source = "agent",
    ) -> bool:
        """One ``security_events`` row as the worker role (``safety.events`` sanitizes the
        details: summaries such as categories, scores, tool names, never content). A
        failure is logged by class and never ends the run."""
        try:
            async with self._sessions() as session, session.begin():
                await record_security_event(
                    session,
                    workspace_id=run.workspace_id,
                    user_id=run.user_id,
                    run_id=run.id,
                    category=category,
                    source=source,
                    severity=severity,
                    detector=detector,
                    details=details,
                )
        except Exception as exc:  # noqa: BLE001 - detection bookkeeping must not end a run
            logger.warning("security event not recorded", extra={"error_class": type(exc).__name__})
            return False
        return True
