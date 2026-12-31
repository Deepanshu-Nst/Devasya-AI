"""Ends live voice sessions when the speaker loses access to the workspace.

Same signal as the collaboration service (``apps/collab/src/access``): row triggers on
``memberships`` raise ``pg_notify('devasya_access', …)`` after commit (migration 0003). One
dedicated asyncpg connection per API process LISTENs on that channel:

* a membership ``delete`` ends every live session of that user in that workspace;
* a membership ``update`` (role change) or an unparseable payload re-checks the affected
  sessions against the database (role changes alone do not end a session: every write a
  voice turn makes is authorised again per request);
* after every (re)connect all live sessions are re-checked, because notifications sent while
  the listener was down are lost;
* a slow periodic re-check is the backstop for a listener that cannot connect at all.

Ending a session cancels the in-flight answer and speech, closes the socket and releases the
session slot (``VoiceRuntime.shutdown``).
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.ask.pipeline import tenant_transaction

logger = logging.getLogger("devasya_api.voice.access")

ACCESS_CHANNEL = "devasya_access"
REVOKED_REASON = "access_revoked"
RECHECK_INTERVAL_S = 60.0


class Revocable(Protocol):
    user_id: UUID
    workspace_id: UUID

    async def revoke(self, reason: str) -> None: ...


Key = tuple[UUID, UUID]  # (workspace_id, user_id)


class VoiceSessionRegistry:
    """Live voice sessions of this process, by workspace and user."""

    def __init__(self) -> None:
        self._sessions: dict[Key, set[Revocable]] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def add(self, session: Revocable) -> None:
        self._sessions.setdefault((session.workspace_id, session.user_id), set()).add(session)

    def discard(self, session: Revocable) -> None:
        key = (session.workspace_id, session.user_id)
        live = self._sessions.get(key)
        if live is None:
            return
        live.discard(session)
        if not live:
            del self._sessions[key]

    def keys(self) -> list[Key]:
        return list(self._sessions)

    def count(self) -> int:
        return sum(len(v) for v in self._sessions.values())

    def revoke(self, workspace_id: UUID, user_id: UUID) -> int:
        """End every live session of ``user_id`` in ``workspace_id``. Returns how many."""
        live = list(self._sessions.pop((workspace_id, user_id), ()))
        for session in live:
            task = asyncio.ensure_future(session.revoke(REVOKED_REASON))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        if live:
            logger.info("voice sessions revoked", extra={"sessions": len(live)})
        return len(live)

    async def drain(self) -> None:
        """Wait for pending revocations (tests and shutdown)."""
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)


MemberCheck = Callable[[UUID, UUID], Awaitable[bool]]


def membership_check(factory: async_sessionmaker[AsyncSession]) -> MemberCheck:
    """``True`` while ``user_id`` is still a member of ``workspace_id`` (as that user, RLS on)."""

    async def check(workspace_id: UUID, user_id: UUID) -> bool:
        async with tenant_transaction(factory, user_id) as session:
            row = await session.execute(
                text("SELECT 1 FROM memberships WHERE workspace_id = :w AND user_id = :u"),
                {"w": workspace_id, "u": user_id},
            )
            return row.first() is not None

    return check


def parse_event(payload: str | None) -> dict[str, Any] | None:
    """A membership event ``{op, workspace_id, user_id}``; None for anything else."""
    if not payload:
        return None
    try:
        data = json.loads(payload)
        if not isinstance(data, dict) or data.get("type") != "membership":
            return None
        op = data.get("op")
        if op not in ("update", "delete"):
            return None
        return {
            "op": op,
            "workspace_id": UUID(str(data["workspace_id"])),
            "user_id": UUID(str(data["user_id"])),
        }
    except (ValueError, KeyError, TypeError):
        return None


def _is_page_event(payload: str | None) -> bool:
    try:
        return bool(payload) and json.loads(payload or "").get("type") == "page"
    except (ValueError, AttributeError):
        return False


def asyncpg_dsn(sqlalchemy_url: str) -> str:
    return sqlalchemy_url.replace("postgresql+asyncpg://", "postgresql://", 1)


class VoiceAccessWatcher:
    """LISTEN ``devasya_access`` with backoff reconnects; ends revoked voice sessions."""

    def __init__(
        self,
        registry: VoiceSessionRegistry,
        dsn: str,
        is_member: MemberCheck,
        *,
        base_delay_s: float = 0.5,
        max_delay_s: float = 30.0,
        recheck_interval_s: float = RECHECK_INTERVAL_S,
    ) -> None:
        self._registry = registry
        self._dsn = dsn
        self._is_member = is_member
        self._base = base_delay_s
        self._max = max_delay_s
        self._interval = recheck_interval_s
        self._task: asyncio.Task[None] | None = None
        self._recheck_task: asyncio.Task[None] | None = None
        self._pending: set[asyncio.Task[None]] = set()
        self.listening = asyncio.Event()

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="voice-access-listener")
        self._recheck_task = asyncio.create_task(self._periodic(), name="voice-access-recheck")

    async def stop(self) -> None:
        tasks = [t for t in (self._task, self._recheck_task, *self._pending) if t is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def recheck(self, keys: list[Key] | None = None) -> None:
        for workspace_id, user_id in keys if keys is not None else self._registry.keys():
            try:
                still_member = await self._is_member(workspace_id, user_id)
            except Exception as exc:  # noqa: BLE001 - a failed check keeps the session
                logger.warning(
                    "voice access recheck failed", extra={"error_type": type(exc).__name__}
                )
                continue
            if not still_member:
                self._registry.revoke(workspace_id, user_id)

    def on_notification(self, payload: str | None) -> None:
        event = parse_event(payload)
        if event is not None and event["op"] == "delete":
            self._registry.revoke(event["workspace_id"], event["user_id"])
            return
        if event is None and _is_page_event(payload):
            return  # page archival does not change workspace access
        keys = None if event is None else [(event["workspace_id"], event["user_id"])]
        task = asyncio.ensure_future(self.recheck(keys))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _periodic(self) -> None:
        while True:
            await asyncio.sleep(self._interval)
            await self.recheck()

    async def _run(self) -> None:
        import asyncpg  # type: ignore[import-untyped]  # the SQLAlchemy driver already

        attempt = 0
        while True:
            conn: Any = None
            try:
                conn = await asyncpg.connect(
                    self._dsn,
                    timeout=5,
                    server_settings={"application_name": "devasya-api-voice-access"},
                )
                lost = asyncio.Event()
                conn.add_termination_listener(lambda _c, lost=lost: lost.set())
                await conn.add_listener(
                    ACCESS_CHANNEL, lambda _c, _pid, _ch, payload: self.on_notification(payload)
                )
                attempt = 0
                self.listening.set()
                await self.recheck()  # anything sent while we were not listening is lost
                await lost.wait()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "voice access listener failed", extra={"error_type": type(exc).__name__}
                )
            finally:
                self.listening.clear()
                if conn is not None:
                    with suppress(Exception):
                        await asyncio.shield(conn.close(timeout=2))
            attempt += 1
            delay = min(self._max, self._base * 2 ** min(attempt, 10))
            await asyncio.sleep(delay * (0.5 + random.random() / 2))  # noqa: S311 - jitter
