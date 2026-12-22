"""Changeset service: propose, list/get, approve (= apply), reject and undo.

Contract: docs/architecture/m4-m5-integration-contract.md section 4 and
docs/architecture/agent-changesets.md.

* Proposals are created by tools (agent, MCP, voice) with the initiating user's identity;
  nothing in the workspace changes until that user approves.
* Approve runs in three short transactions so no database lock is held across HTTP calls:
  (A) lock the row, check state and role, mark ``approved``; (B) lock again and run page
  operations through ``services.pages`` (inside a savepoint); (C) after the collab call (or an
  external tool call), lock again and record the final status. Every step is idempotent: a
  concurrent or repeated approve either sees the final status or repeats a no-op (collab
  remembers applied changeset ids).
* Document content is only ever changed through the collab document service.
* Only the actor, holding the editor/owner role at that moment, may decide a changeset.
* Logs carry ids, statuses and error classes only: never document text or operations.
"""

from __future__ import annotations

import inspect
import json
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import and_, func, insert, null, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.auth.protocols import Principal
from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError, ConflictError, ForbiddenError, NotFoundError
from devasya_api.db.models import AgentRun, Changeset, ChangesetEvent, Page
from devasya_api.db.rls import set_request_context
from devasya_api.documents.client import (
    DocumentService,
    DocumentServiceUnavailableError,
    HttpDocumentClient,
)
from devasya_api.documents.models import ApplyResult
from devasya_api.domain.changesets import (
    DOC_OPS,
    PAGE_OPS,
    ArchivePageOp,
    ChangesetDetail,
    ChangesetEventOut,
    ChangesetPreview,
    ChangesetStatus,
    ChangesetSummary,
    CreatePageOp,
    ExternalToolOp,
    MovePageOp,
    RenamePageOp,
    RestorePageOp,
    UndoResponse,
    public_operations,
)
from devasya_api.domain.roles import Permission
from devasya_api.domain.schemas import PageCreate, PageMove, PageUpdate, Paginated
from devasya_api.services import page_tree, pages
from devasya_api.services.access import require_permission
from devasya_api.services.pagination import decode_time_cursor, encode_cursor

logger = logging.getLogger("devasya_api.changesets")

MAX_OPERATIONS_BYTES = 200_000
_ERROR_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_OPEN_STATUSES = ("draft", "awaiting_approval", "approved")
_ORIGINS = {"agent": "agent", "mcp_server": "mcp", "voice": "voice"}


class ExternalToolExecutor(Protocol):
    """Runs an approved ``external_tool_call`` (provided by the MCP client, W4)."""

    async def __call__(
        self,
        *,
        user_id: UUID,
        workspace_id: UUID,
        changeset_id: UUID,
        tool: str,
        arguments: dict[str, Any],
    ) -> None: ...


RunDecidedHook = Callable[[UUID], Awaitable[None] | None]


def origin_for(tool_origin: str) -> str:
    """Tool origin (``agent``/``mcp_server``/``voice``) -> ``changesets.origin``."""
    return _ORIGINS.get(tool_origin, "agent")


@dataclass(frozen=True, slots=True)
class Proposal:
    """Everything needed to store a pending changeset."""

    workspace_id: UUID
    user_id: UUID
    origin: str
    operation_type: str
    page_id: UUID | None
    operations: list[dict[str, Any]]
    summary: str
    preview: ChangesetPreview
    source_revision: int | None = None
    run_id: UUID | None = None
    idempotency_key: str | None = None


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def _safe_code(exc: AppError, default: str = "apply_failed") -> str:
    return exc.code if _ERROR_CODE.match(exc.code) else default


@asynccontextmanager
async def _tx(
    factory: async_sessionmaker[AsyncSession], user_id: UUID
) -> AsyncIterator[AsyncSession]:
    async with factory() as session, session.begin():
        await set_request_context(session, user_id)
        yield session


def invalid_state(message: str) -> AppError:
    return AppError(message, code="invalid_state", status_code=409)


async def _event(
    session: AsyncSession,
    cs: Changeset,
    user_id: UUID,
    event: str,
    detail: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        insert(ChangesetEvent).values(
            changeset_id=cs.id,
            workspace_id=cs.workspace_id,
            actor_user_id=user_id,
            event=event,
            detail=_jsonable(detail or {}),
        )
    )


async def _lock(session: AsyncSession, workspace_id: UUID, changeset_id: UUID) -> Changeset:
    """Row lock (``FOR UPDATE``). RLS limits this to the actor's own changesets."""
    row = (
        await session.execute(
            select(Changeset)
            .where(Changeset.workspace_id == workspace_id, Changeset.id == changeset_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Changeset not found.")
    return row


def _preview_of(raw: Any) -> ChangesetPreview:
    try:
        return ChangesetPreview.model_validate(raw or {})
    except ValidationError:
        return ChangesetPreview()


def _summary_of(cs: Changeset, title: str | None) -> ChangesetSummary:
    preview = _preview_of(cs.preview)
    return ChangesetSummary(
        id=cs.id,
        workspace_id=cs.workspace_id,
        page_id=cs.page_id,
        page_title=title if title is not None else (preview.page_title or None),
        agent_run_id=cs.agent_run_id,
        origin=cs.origin,
        operation_type=cs.operation_type,
        status=ChangesetStatus(cs.status),
        summary=cs.summary,
        error_code=cs.error_code,
        reverts_changeset_id=cs.reverts_changeset_id,
        reverted_by_changeset_id=cs.reverted_by_changeset_id,
        created_at=cs.created_at,
        approved_at=cs.approved_at,
        applied_at=cs.applied_at,
        reverted_at=cs.reverted_at,
    )


_WITH_TITLE = select(Changeset, Page.title).outerjoin(
    Page, and_(Page.workspace_id == Changeset.workspace_id, Page.id == Changeset.page_id)
)


async def _detail(session: AsyncSession, workspace_id: UUID, changeset_id: UUID) -> ChangesetDetail:
    row = (
        await session.execute(
            _WITH_TITLE.where(
                Changeset.workspace_id == workspace_id, Changeset.id == changeset_id
            ).execution_options(populate_existing=True)
        )
    ).first()
    if row is None:
        raise NotFoundError("Changeset not found.")
    cs, title = row
    events = (
        await session.execute(
            select(ChangesetEvent)
            .where(
                ChangesetEvent.changeset_id == changeset_id,
                ChangesetEvent.workspace_id == workspace_id,
            )
            .order_by(ChangesetEvent.id)
        )
    ).scalars()
    base = _summary_of(cs, title)
    return ChangesetDetail(
        **base.model_dump(),
        source_revision=cs.source_revision,
        resulting_revision=cs.resulting_revision,
        operations=public_operations(list(cs.operations or [])),
        preview=_preview_of(cs.preview),
        conflict=cs.conflict,
        events=[
            ChangesetEventOut(event=e.event, detail=dict(e.detail or {}), created_at=e.created_at)
            for e in events
        ],
    )


# ------------------------------------------------------------------------------ propose
async def propose(
    factory: async_sessionmaker[AsyncSession], proposal: Proposal
) -> ChangesetSummary:
    """Store a pending changeset (``awaiting_approval``). Idempotent per idempotency key.

    The caller (a tool) builds the operations and the preview, from a fresh collab snapshot
    for document edits. Viewers get 403, non-members 404.
    """
    if len(json.dumps(proposal.operations, default=str)) > MAX_OPERATIONS_BYTES:
        raise AppError(
            "The proposed change is too large.", code="changeset_too_large", status_code=422
        )
    async with _tx(factory, proposal.user_id) as session:
        await require_permission(
            session, proposal.user_id, proposal.workspace_id, Permission.EDIT_PAGES
        )
        existing = await _by_key(session, proposal)
        if existing is not None:
            return existing
        changeset_id = uuid4()
        try:
            async with session.begin_nested():
                await session.execute(
                    insert(Changeset).values(
                        id=changeset_id,
                        workspace_id=proposal.workspace_id,
                        page_id=proposal.page_id,
                        agent_run_id=proposal.run_id,
                        actor_user_id=proposal.user_id,
                        origin=proposal.origin,
                        operation_type=proposal.operation_type,
                        status="awaiting_approval",
                        source_revision=proposal.source_revision,
                        operations=_jsonable(proposal.operations),
                        preview=proposal.preview.model_dump(mode="json", by_alias=True),
                        summary=proposal.summary[:4000],
                        idempotency_key=proposal.idempotency_key,
                    )
                )
        except IntegrityError:
            raced = await _by_key(session, proposal)
            if raced is None:
                raise
            return raced
        cs = await _lock(session, proposal.workspace_id, changeset_id)
        await _event(
            session,
            cs,
            proposal.user_id,
            "proposed",
            {
                "operation_type": proposal.operation_type,
                "origin": proposal.origin,
                "run_id": proposal.run_id,
            },
        )
        title = proposal.preview.page_title or None
        return _summary_of(cs, title)


async def _by_key(session: AsyncSession, proposal: Proposal) -> ChangesetSummary | None:
    if proposal.idempotency_key is None:
        return None
    row = (
        await session.execute(
            _WITH_TITLE.where(
                Changeset.workspace_id == proposal.workspace_id,
                Changeset.idempotency_key == proposal.idempotency_key,
            ).execution_options(populate_existing=True)
        )
    ).first()
    if row is None:
        return None
    cs, title = row
    if cs.operation_type != proposal.operation_type:
        raise ConflictError(
            "The idempotency key was used for a different change.", code="idempotency_conflict"
        )
    return _summary_of(cs, title)


# ------------------------------------------------------------------------------ page ops
async def _title_of(session: AsyncSession, workspace_id: UUID, page_id: UUID) -> str:
    title = (
        await session.execute(
            select(Page.title).where(
                Page.workspace_id == workspace_id,
                Page.id == page_id,
                Page.archived_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if title is None:
        raise NotFoundError("Page not found.")
    return str(title)


async def _apply_page_ops(
    session: AsyncSession,
    principal: Principal,
    workspace_id: UUID,
    operations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Run page operations in order; returns their inverse operations (last first)."""
    inverse: list[dict[str, Any]] = []
    for raw in operations:
        kind = raw.get("op")
        if kind == "create_page":
            create = CreatePageOp.model_validate(raw)
            await pages.create_page(
                session,
                principal,
                workspace_id,
                PageCreate(title=create.title, parent_page_id=create.parent_page_id),
                page_id=create.page_id,
            )
            inverse.append(
                ArchivePageOp(op="archive_page", page_id=create.page_id).model_dump(mode="json")
            )
        elif kind == "rename_page":
            rename = RenamePageOp.model_validate(raw)
            current = await _title_of(session, workspace_id, rename.page_id)
            await pages.update_page(
                session, principal, workspace_id, rename.page_id, PageUpdate(title=rename.title)
            )
            inverse.append(
                RenamePageOp(
                    op="rename_page",
                    page_id=rename.page_id,
                    title=current,
                    previous_title=rename.title,
                ).model_dump(mode="json")
            )
        elif kind == "move_page":
            move = MovePageOp.model_validate(raw)
            detail = await pages.get_page(session, principal.user_id, workspace_id, move.page_id)
            await pages.update_page(
                session,
                principal,
                workspace_id,
                move.page_id,
                PageUpdate(move=PageMove(parent_page_id=move.new_parent_page_id)),
            )
            inverse.append(
                MovePageOp(
                    op="move_page",
                    page_id=move.page_id,
                    new_parent_page_id=detail.parent_page_id,
                    previous_parent_page_id=move.new_parent_page_id,
                ).model_dump(mode="json")
            )
        elif kind == "archive_page":
            archive = ArchivePageOp.model_validate(raw)
            ids = await page_tree.subtree_ids(session, workspace_id, archive.page_id)
            if not ids:
                raise NotFoundError("Page not found.")
            await pages.archive_page(session, principal, workspace_id, archive.page_id)
            inverse.append(
                RestorePageOp(op="restore_page", page_id=archive.page_id, page_ids=ids).model_dump(
                    mode="json"
                )
            )
        elif kind == "restore_page":
            restore = RestorePageOp.model_validate(raw)
            await pages.restore_subtree(session, principal, workspace_id, restore.page_ids)
            inverse.append(
                ArchivePageOp(op="archive_page", page_id=restore.page_id).model_dump(mode="json")
            )
        else:
            raise AppError("Unsupported operation.", code="invalid_changeset", status_code=422)
    inverse.reverse()
    return inverse


# ------------------------------------------------------------------------------ service
@dataclass(slots=True)
class ChangesetService:
    """Dependencies of the decide/undo flows (one instance per process).

    ``on_run_decided`` is called (after commit) with the run id once the last pending
    changeset of an agent run has been decided; the agent worker wires it to its resume job.
    ``external_executor`` runs approved ``external_tool_call`` changesets (MCP client).
    """

    session_factory: async_sessionmaker[AsyncSession]
    settings: Settings
    documents: DocumentService | None = None
    external_executor: ExternalToolExecutor | None = None
    on_run_decided: RunDecidedHook | None = None

    # ---------------------------------------------------------------------- reads
    async def get(self, user_id: UUID, workspace_id: UUID, changeset_id: UUID) -> ChangesetDetail:
        async with _tx(self.session_factory, user_id) as session:
            await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
            return await _detail(session, workspace_id, changeset_id)

    async def list_changesets(
        self,
        user_id: UUID,
        workspace_id: UUID,
        *,
        status: ChangesetStatus | None = None,
        run_id: UUID | None = None,
        limit: int = 30,
        cursor: str | None = None,
    ) -> Paginated[ChangesetSummary]:
        async with _tx(self.session_factory, user_id) as session:
            await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
            stmt = _WITH_TITLE.where(
                Changeset.workspace_id == workspace_id, Changeset.actor_user_id == user_id
            )
            if status is not None:
                stmt = stmt.where(Changeset.status == status.value)
            if run_id is not None:
                stmt = stmt.where(Changeset.agent_run_id == run_id)
            if cursor:
                ts, row_id = decode_time_cursor(cursor)
                stmt = stmt.where(
                    (Changeset.created_at < ts)
                    | ((Changeset.created_at == ts) & (Changeset.id < row_id))
                )
            rows = (
                await session.execute(
                    stmt.order_by(Changeset.created_at.desc(), Changeset.id.desc()).limit(limit + 1)
                )
            ).all()
            window = rows[:limit]
            next_cursor = None
            if len(rows) > limit:
                last = window[-1][0]
                next_cursor = encode_cursor(last.created_at, last.id)
            return Paginated[ChangesetSummary](
                items=[_summary_of(cs, title) for cs, title in window], next_cursor=next_cursor
            )

    # ---------------------------------------------------------------------- approve
    async def approve(
        self, user_id: UUID, workspace_id: UUID, changeset_id: UUID
    ) -> ChangesetDetail:
        """Approve = apply. Returns the detail with status applied, conflicted or failed."""
        async with _tx(self.session_factory, user_id) as session:
            await require_permission(session, user_id, workspace_id, Permission.EDIT_PAGES)
            cs = await _lock(session, workspace_id, changeset_id)
            if cs.status == "applied":
                return await _detail(session, workspace_id, changeset_id)
            external = cs.operation_type == "external_tool_call"
            allowed = (
                ("awaiting_approval",) if external else ("awaiting_approval", "approved", "failed")
            )
            if cs.status not in allowed:
                raise invalid_state(f"A changeset that is {cs.status} cannot be approved.")
            if external and self.external_executor is None:
                raise AppError(
                    "External tools are not available.",
                    code="external_tools_unavailable",
                    status_code=503,
                )
            if cs.status != "approved":
                await session.execute(
                    update(Changeset)
                    .where(Changeset.id == cs.id)
                    .values(
                        status="approved",
                        approved_at=func.now(),
                        decided_by=user_id,
                        error_code=None,
                        conflict=null(),
                    )
                )
                await _event(session, cs, user_id, "approved", {"from": cs.status})
        run_id = await self._execute(user_id, workspace_id, changeset_id)
        await self._notify(run_id)
        return await self.get(user_id, workspace_id, changeset_id)

    # ---------------------------------------------------------------------- reject
    async def reject(
        self, user_id: UUID, workspace_id: UUID, changeset_id: UUID
    ) -> ChangesetDetail:
        run_id: UUID | None = None
        async with _tx(self.session_factory, user_id) as session:
            await require_permission(session, user_id, workspace_id, Permission.EDIT_PAGES)
            cs = await _lock(session, workspace_id, changeset_id)
            if cs.status == "rejected":
                return await _detail(session, workspace_id, changeset_id)
            if cs.status not in ("awaiting_approval", "draft"):
                raise invalid_state(f"A changeset that is {cs.status} cannot be rejected.")
            await session.execute(
                update(Changeset)
                .where(Changeset.id == cs.id)
                .values(status="rejected", rejected_at=func.now(), decided_by=user_id)
            )
            await _event(session, cs, user_id, "rejected")
            run_id = await self._resume_if_last(session, cs)
            detail = await _detail(session, workspace_id, changeset_id)
        await self._notify(run_id)
        return detail

    # ---------------------------------------------------------------------- undo
    async def undo(self, user_id: UUID, workspace_id: UUID, changeset_id: UUID) -> UndoResponse:
        """Apply a compensating ``revert`` changeset; the original becomes ``reverted``."""
        async with _tx(self.session_factory, user_id) as session:
            await require_permission(session, user_id, workspace_id, Permission.EDIT_PAGES)
            original = await _lock(session, workspace_id, changeset_id)
            if original.operation_type == "revert" or not original.inverse_operations:
                raise AppError(
                    "This change cannot be undone.", code="not_undoable", status_code=409
                )
            if original.status != "applied" or original.reverted_by_changeset_id is not None:
                raise invalid_state("Only an applied change that is not undone can be undone.")
            revert_id = uuid4()
            title = (
                await session.execute(
                    select(Page.title).where(
                        Page.workspace_id == workspace_id, Page.id == original.page_id
                    )
                )
            ).scalar_one_or_none()
            preview = ChangesetPreview(page_title=title or _preview_of(original.preview).page_title)
            await session.execute(
                insert(Changeset).values(
                    id=revert_id,
                    workspace_id=workspace_id,
                    page_id=original.page_id,
                    agent_run_id=None,
                    actor_user_id=user_id,
                    origin="user",
                    operation_type="revert",
                    status="approved",
                    source_revision=original.resulting_revision,
                    operations=_jsonable(original.inverse_operations),
                    preview=preview.model_dump(mode="json", by_alias=True),
                    summary=f"Undo: {original.summary}"[:4000],
                    reverts_changeset_id=original.id,
                )
            )
            await session.execute(
                update(Changeset)
                .where(Changeset.id == revert_id)
                .values(approved_at=func.now(), decided_by=user_id)
            )
            # The claim keeps a second concurrent undo out until this one is decided.
            await session.execute(
                update(Changeset)
                .where(Changeset.id == original.id)
                .values(reverted_by_changeset_id=revert_id)
            )
            revert = await _lock(session, workspace_id, revert_id)
            await _event(session, original, user_id, "undo_requested", {"revert_id": revert_id})
            await _event(session, revert, user_id, "proposed", {"operation_type": "revert"})
            await _event(session, revert, user_id, "approved")
        try:
            await self._execute(user_id, workspace_id, revert_id)
        except DocumentServiceUnavailableError:
            await self._release_undo(user_id, workspace_id, original.id, revert_id, "failed")
            raise
        async with _tx(self.session_factory, user_id) as session:
            revert = await _lock(session, workspace_id, revert_id)
            original = await _lock(session, workspace_id, changeset_id)
            if revert.status == "applied":
                await session.execute(
                    update(Changeset)
                    .where(Changeset.id == original.id)
                    .values(status="reverted", reverted_at=func.now())
                )
                await _event(session, original, user_id, "reverted", {"revert_id": revert_id})
                return UndoResponse(
                    revert=await _detail(session, workspace_id, revert_id),
                    original=await _detail(session, workspace_id, changeset_id),
                )
            conflict = revert.conflict
            failed = revert.status
            code = revert.error_code
            await session.execute(
                update(Changeset)
                .where(Changeset.id == original.id)
                .values(reverted_by_changeset_id=None)
            )
        if failed == "conflicted":
            raise AppError(
                "The page changed after this change was applied; undo would overwrite newer edits.",
                code="undo_conflict",
                status_code=409,
                details=[conflict or {}],
            )
        raise AppError(
            "The change could not be undone.", code=code or "undo_failed", status_code=409
        )

    async def _release_undo(
        self, user_id: UUID, workspace_id: UUID, original_id: UUID, revert_id: UUID, status: str
    ) -> None:
        async with _tx(self.session_factory, user_id) as session:
            revert = await _lock(session, workspace_id, revert_id)
            await session.execute(
                update(Changeset)
                .where(Changeset.id == revert_id)
                .values(status=status, error_code="document_service_unavailable")
            )
            await _event(
                session, revert, user_id, "apply_failed", {"code": "document_service_unavailable"}
            )
            await session.execute(
                update(Changeset)
                .where(Changeset.id == original_id)
                .values(reverted_by_changeset_id=None)
            )

    # ---------------------------------------------------------------------- apply
    async def _execute(self, user_id: UUID, workspace_id: UUID, changeset_id: UUID) -> UUID | None:
        """Phases B and C for a changeset in status ``approved``. Returns a run to resume."""
        principal = Principal(user_id=user_id)
        async with _tx(self.session_factory, user_id) as session:
            cs = await _lock(session, workspace_id, changeset_id)
            if cs.status != "approved":
                return None  # decided concurrently
            await _event(session, cs, user_id, "apply_started")
            operations = list(cs.operations or [])
            external = cs.operation_type == "external_tool_call"
            page_ops = [o for o in operations if o.get("op") in PAGE_OPS]
            doc_ops = [o for o in operations if o.get("op") in DOC_OPS]
            if page_ops and cs.inverse_operations is None:
                try:
                    async with session.begin_nested():
                        inverse = await _apply_page_ops(session, principal, workspace_id, page_ops)
                except AppError as exc:
                    # The savepoint rollback expired the loaded row: reload before use.
                    cs = await _lock(session, workspace_id, changeset_id)
                    return await self._finalize(
                        session, cs, user_id, "failed", error_code=_safe_code(exc)
                    )
                cs = await _lock(session, workspace_id, changeset_id)  # page ops expire state
                await session.execute(
                    update(Changeset)
                    .where(Changeset.id == cs.id)
                    .values(inverse_operations=inverse)
                )
            if not doc_ops and not external:
                return await self._finalize(session, cs, user_id, "applied")
            page_id, source_revision = cs.page_id, cs.source_revision or 0
            had_page_inverse = bool(page_ops)

        result: ApplyResult | None = None
        failure: str | None = None
        if external:
            failure = await self._run_external(user_id, workspace_id, changeset_id, operations)
        elif page_id is None:
            failure = "invalid_changeset"
        else:
            try:
                if self.documents is None:
                    raise DocumentServiceUnavailableError  # noqa: TRY301
                result = await self.documents.apply(
                    user_id=user_id,
                    workspace_id=workspace_id,
                    page_id=page_id,
                    changeset_id=changeset_id,
                    source_revision=source_revision,
                    operations=doc_ops,
                )
            except DocumentServiceUnavailableError:
                await self._record_unavailable(user_id, workspace_id, changeset_id)
                raise
            except NotFoundError:
                failure = "page_not_found"
            except ForbiddenError:
                failure = "forbidden"
            except AppError as exc:
                failure = _safe_code(exc)

        async with _tx(self.session_factory, user_id) as session:
            cs = await _lock(session, workspace_id, changeset_id)
            if cs.status != "approved":
                return None
            if failure is not None:
                return await self._finalize(session, cs, user_id, "failed", error_code=failure)
            if result is not None and result.status == "conflict":
                conflict = {"conflicts": [c.model_dump() for c in result.conflicts]}
                return await self._finalize(
                    session, cs, user_id, "conflicted", conflict=conflict, error_code="conflict"
                )
            return await self._finalize(
                session,
                cs,
                user_id,
                "applied",
                resulting_revision=result.revision if result is not None else None,
                inverse=None if had_page_inverse or result is None else result.inverse_operations,
            )

    async def _run_external(
        self,
        user_id: UUID,
        workspace_id: UUID,
        changeset_id: UUID,
        operations: list[dict[str, Any]],
    ) -> str | None:
        """Run the external tool once. Returns an error code or ``None``. Never retried."""
        executor = self.external_executor
        try:
            call = ExternalToolOp.model_validate(operations[0])
            if executor is None:
                return "external_tools_unavailable"
            await executor(
                user_id=user_id,
                workspace_id=workspace_id,
                changeset_id=changeset_id,
                tool=call.tool,
                arguments=call.arguments,
            )
        except (ValidationError, IndexError):
            return "invalid_changeset"
        except Exception as exc:  # noqa: BLE001 - the changeset records the failure
            logger.warning("external tool call failed", extra={"error_class": type(exc).__name__})
            return "external_call_failed"
        return None

    async def _record_unavailable(
        self, user_id: UUID, workspace_id: UUID, changeset_id: UUID
    ) -> None:
        """Document service down: the changeset stays ``approved`` so approve can be retried."""
        async with _tx(self.session_factory, user_id) as session:
            cs = await _lock(session, workspace_id, changeset_id)
            await _event(
                session, cs, user_id, "apply_failed", {"code": "document_service_unavailable"}
            )

    async def _finalize(
        self,
        session: AsyncSession,
        cs: Changeset,
        user_id: UUID,
        status: str,
        *,
        resulting_revision: int | None = None,
        inverse: list[dict[str, Any]] | None = None,
        conflict: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> UUID | None:
        values: dict[str, Any] = {
            "status": status,
            "error_code": error_code,
            # SQL NULL, not a JSON null (the column constraint only allows an object or NULL).
            "conflict": conflict if conflict is not None else null(),
        }
        if status == "applied":
            values["applied_at"] = func.now()
            if resulting_revision is not None:
                values["resulting_revision"] = resulting_revision
            if inverse is not None:
                values["inverse_operations"] = _jsonable(inverse)
        await session.execute(update(Changeset).where(Changeset.id == cs.id).values(**values))
        event = {"applied": "applied", "conflicted": "conflicted"}.get(status, "apply_failed")
        detail: dict[str, Any] = {}
        if error_code:
            detail["code"] = error_code
        if resulting_revision is not None:
            detail["revision"] = resulting_revision
        if conflict:
            detail["conflicts"] = len(conflict.get("conflicts", []))
        await _event(session, cs, user_id, event, detail)
        return await self._resume_if_last(session, cs)

    async def _resume_if_last(self, session: AsyncSession, cs: Changeset) -> UUID | None:
        """Flag the agent run for resume when none of its changesets still awaits a decision."""
        run_id = cs.agent_run_id
        if run_id is None:
            return None
        pending = (
            await session.execute(
                select(func.count())
                .select_from(Changeset)
                .where(
                    Changeset.workspace_id == cs.workspace_id,
                    Changeset.agent_run_id == run_id,
                    Changeset.id != cs.id,
                    Changeset.status.in_(_OPEN_STATUSES),
                )
            )
        ).scalar_one()
        if pending:
            return None
        await session.execute(
            update(AgentRun)
            .where(AgentRun.id == run_id, AgentRun.workspace_id == cs.workspace_id)
            .values(
                resume_requested_at=func.now(),
                # M9: a decision made here adopts a pre-M9 run (no queue) into this API's
                # queue so it can resume; a run owned by another queue keeps its owner.
                queue_name=func.coalesce(AgentRun.queue_name, self.settings.agent_queue_name),
            )
        )
        return run_id

    async def _notify(self, run_id: UUID | None) -> None:
        if run_id is None or self.on_run_decided is None:
            return
        try:
            result = self.on_run_decided(run_id)
            if inspect.isawaitable(result):
                await result
        except Exception as exc:  # noqa: BLE001 - the decision is committed regardless
            logger.error(  # noqa: TRY400 - no exc_info on purpose
                "run resume hook failed", extra={"error_class": type(exc).__name__}
            )


def build_changeset_service(state: Any) -> ChangesetService:
    """Service from ``app.state`` (``session_factory``, ``settings``; optional overrides).

    Optional state attributes: ``document_client`` (a ``DocumentService``),
    ``external_tool_executor`` and ``on_run_decided`` (set by the agent worker / MCP client).
    """
    settings: Settings = state.settings
    documents = getattr(state, "document_client", None) or HttpDocumentClient(settings)
    return ChangesetService(
        session_factory=state.session_factory,
        settings=settings,
        documents=documents,
        external_executor=getattr(state, "external_tool_executor", None),
        on_run_decided=getattr(state, "on_run_decided", None),
    )
