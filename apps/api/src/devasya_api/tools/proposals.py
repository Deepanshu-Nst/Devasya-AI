"""Write tools: every one only creates a pending changeset (``ChangesetRef``).

Nothing here changes workspace content. The user approves (or rejects) the proposal later
through the changeset API; document edits are then applied by the collab document service.
Document proposals are validated against a fresh collab snapshot (block ids and
fingerprints), so a stale edit is refused with a precise reason instead of being proposed.
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID, uuid4

from pydantic import Field

from devasya_api.documents.diff import (
    check_operations,
    diff_for_new_blocks,
    preview_diff,
)
from devasya_api.documents.markdown import (
    MarkdownError,
    append_position,
    chunk_insert_ops,
    markdown_to_blocks,
    reassign_ids,
)
from devasya_api.documents.models import Snapshot
from devasya_api.domain.changesets import (
    AfterPosition,
    ArchivePageOp,
    ChangesetPreview,
    CreatePageOp,
    InsertBlocksOp,
    MoveChange,
    MovePageOp,
    ParentRef,
    RenamePageOp,
    TitleChange,
    ToolDocOp,
)
from devasya_api.domain.roles import Role
from devasya_api.domain.schemas import PageDetail
from devasya_api.services import page_tree, pages
from devasya_api.services.changesets import Proposal, origin_for, propose
from devasya_api.tools.registry import (
    ChangesetRef,
    PermissionClass,
    ToolContext,
    ToolError,
    ToolInput,
    ToolSpec,
)
from devasya_api.tools.workspace import translated

MAX_MARKDOWN_CHARS = 40_000


async def _page(ctx: ToolContext, page_id: UUID) -> PageDetail:
    async with ctx.tenant() as session:
        return await pages.get_page(session, ctx.user_id, ctx.workspace_id, page_id)


async def _snapshot(ctx: ToolContext, page_id: UUID) -> Snapshot:
    documents = ctx.service("documents")
    snapshot: Snapshot = await documents.snapshot(
        user_id=ctx.user_id, workspace_id=ctx.workspace_id, page_id=page_id
    )
    return snapshot


async def _store(
    ctx: ToolContext,
    *,
    operation_type: str,
    page_id: UUID,
    operations: list[dict[str, Any]],
    summary: str,
    preview: ChangesetPreview,
    source_revision: int | None = None,
) -> ChangesetRef:
    row = await propose(
        ctx.session_factory,
        Proposal(
            workspace_id=ctx.workspace_id,
            user_id=ctx.user_id,
            origin=origin_for(ctx.origin),
            operation_type=operation_type,
            page_id=page_id,
            operations=operations,
            summary=summary,
            preview=preview,
            source_revision=source_revision,
            run_id=ctx.run_id,
            idempotency_key=ctx.idempotency_key,
        ),
    )
    return ChangesetRef(
        changeset_id=row.id,
        status=row.status.value,
        operation_type=row.operation_type,
        page_id=row.page_id,
        summary=row.summary,
    )


def _markdown(content: str) -> list[Any]:
    try:
        return markdown_to_blocks(content)
    except MarkdownError as exc:
        raise ToolError("invalid_arguments", str(exc)) from exc


def _dump(model: Any) -> dict[str, Any]:
    dumped: dict[str, Any] = model.model_dump(mode="json", exclude_none=True)
    return dumped


# =============================================================================== create_page
class CreatePageInput(ToolInput):
    title: Annotated[str, Field(min_length=1, max_length=200)]
    parent_page_id: UUID | None = None
    content_markdown: Annotated[str, Field(max_length=MAX_MARKDOWN_CHARS)] = ""


@translated
async def create_page(ctx: ToolContext, args: CreatePageInput) -> ChangesetRef:
    if args.parent_page_id is not None:
        await _page(ctx, args.parent_page_id)
    blocks = _markdown(args.content_markdown)
    page_id = uuid4()
    operations: list[dict[str, Any]] = [
        _dump(
            CreatePageOp(
                op="create_page",
                page_id=page_id,
                title=args.title,
                parent_page_id=args.parent_page_id,
            )
        )
    ]
    operations.extend(_dump(op) for op in chunk_insert_ops(append_position(), blocks))
    summary = f"Create page “{args.title}”" + (f" with {len(blocks)} blocks" if blocks else "")
    return await _store(
        ctx,
        operation_type="create_page",
        page_id=page_id,
        operations=operations,
        summary=summary,
        preview=ChangesetPreview(page_title=args.title, diff=diff_for_new_blocks(blocks)),
        source_revision=0,
    )


# ====================================================================== prepare_page_changes
class PreparePageChangesInput(ToolInput):
    page_id: UUID
    operations: Annotated[list[ToolDocOp], Field(min_length=1, max_length=50)]
    summary: Annotated[str, Field(max_length=500)] = ""


@translated
async def prepare_page_changes(ctx: ToolContext, args: PreparePageChangesInput) -> ChangesetRef:
    page = await _page(ctx, args.page_id)
    snapshot = await _snapshot(ctx, args.page_id)
    operations: list[dict[str, Any]] = []
    for op in args.operations:
        if isinstance(op, InsertBlocksOp):
            # Callers never choose the ids of new blocks.
            op = op.model_copy(update={"blocks": reassign_ids(op.blocks)})
        operations.append(_dump(op))
    _require_consistent(snapshot, operations)
    diff, truncated = preview_diff(snapshot.blocks, operations)
    return await _store(
        ctx,
        operation_type="edit_page",
        page_id=args.page_id,
        operations=operations,
        summary=args.summary or f"Edit “{page.title}” ({len(operations)} operations)",
        preview=ChangesetPreview(page_title=page.title, diff=diff, diff_truncated=truncated),
        source_revision=snapshot.revision,
    )


def _require_consistent(snapshot: Snapshot, operations: list[dict[str, Any]]) -> None:
    conflicts = check_operations(snapshot.blocks, operations)
    if conflicts:
        reasons = "; ".join(f"operation {c.index}: {c.reason}" for c in conflicts[:5])
        raise ToolError(
            "stale_blocks",
            f"The page changed or the blocks do not match ({reasons}). "
            "Read the page again with get_page_blocks and retry.",
        )


# =============================================================================== append_to_page
class AppendToPageInput(ToolInput):
    page_id: UUID
    content_markdown: Annotated[str, Field(min_length=1, max_length=MAX_MARKDOWN_CHARS)]
    after_block_id: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    summary: Annotated[str, Field(max_length=500)] = ""


@translated
async def append_to_page(ctx: ToolContext, args: AppendToPageInput) -> ChangesetRef:
    page = await _page(ctx, args.page_id)
    blocks = _markdown(args.content_markdown)
    if not blocks:
        raise ToolError("invalid_arguments", "content_markdown has no content.")
    snapshot = await _snapshot(ctx, args.page_id)
    position = (
        AfterPosition(after_block_id=args.after_block_id)
        if args.after_block_id
        else append_position()
    )
    operations = [_dump(op) for op in chunk_insert_ops(position, blocks)]
    _require_consistent(snapshot, operations)
    diff, truncated = preview_diff(snapshot.blocks, operations)
    return await _store(
        ctx,
        operation_type="edit_page",
        page_id=args.page_id,
        operations=operations,
        summary=args.summary or f"Add {len(blocks)} blocks to “{page.title}”",
        preview=ChangesetPreview(page_title=page.title, diff=diff, diff_truncated=truncated),
        source_revision=snapshot.revision,
    )


# =============================================================================== rename_page
class RenamePageInput(ToolInput):
    page_id: UUID
    title: Annotated[str, Field(min_length=1, max_length=200)]


@translated
async def rename_page(ctx: ToolContext, args: RenamePageInput) -> ChangesetRef:
    page = await _page(ctx, args.page_id)
    if page.title == args.title:
        raise ToolError("no_change", "The page already has this title.")
    return await _store(
        ctx,
        operation_type="rename_page",
        page_id=args.page_id,
        operations=[
            _dump(
                RenamePageOp(
                    op="rename_page",
                    page_id=args.page_id,
                    title=args.title,
                    previous_title=page.title,
                )
            )
        ],
        summary=f"Rename “{page.title}” to “{args.title}”",
        preview=ChangesetPreview(
            page_title=page.title,
            title_change=TitleChange(**{"from": page.title, "to": args.title}),
        ),
    )


# =============================================================================== move_page
class MovePageInput(ToolInput):
    page_id: UUID
    new_parent_page_id: UUID | None


@translated
async def move_page(ctx: ToolContext, args: MovePageInput) -> ChangesetRef:
    page = await _page(ctx, args.page_id)
    target: PageDetail | None = None
    if args.new_parent_page_id is not None:
        if args.new_parent_page_id == args.page_id:
            raise ToolError("invalid_parent", "A page cannot be its own parent.")
        target = await _page(ctx, args.new_parent_page_id)
        if any(a.id == args.page_id for a in target.ancestors):
            raise ToolError("invalid_parent", "A page cannot move below one of its sub-pages.")
    if page.parent_page_id == args.new_parent_page_id:
        raise ToolError("no_change", "The page is already there.")
    from_parent = (
        ParentRef(id=None)
        if page.parent_page_id is None
        else ParentRef(id=page.parent_page_id, title=_ancestor_title(page))
    )
    to_parent = (
        ParentRef(id=None) if target is None else ParentRef(id=target.id, title=target.title)
    )
    destination = target.title if target is not None else "the top level"
    return await _store(
        ctx,
        operation_type="move_page",
        page_id=args.page_id,
        operations=[
            _dump(
                MovePageOp(
                    op="move_page",
                    page_id=args.page_id,
                    new_parent_page_id=args.new_parent_page_id,
                    previous_parent_page_id=page.parent_page_id,
                )
            )
        ],
        summary=f"Move “{page.title}” to {destination}",
        preview=ChangesetPreview(
            page_title=page.title, move=MoveChange(from_parent=from_parent, to_parent=to_parent)
        ),
    )


def _ancestor_title(page: PageDetail) -> str | None:
    return page.ancestors[-1].title if page.ancestors else None


# =============================================================================== archive_page
class ArchivePageInput(ToolInput):
    page_id: UUID


@translated
async def archive_page(ctx: ToolContext, args: ArchivePageInput) -> ChangesetRef:
    page = await _page(ctx, args.page_id)
    async with ctx.tenant() as session:
        descendants = len(await page_tree.subtree_ids(session, ctx.workspace_id, args.page_id)) - 1
    suffix = f" and {descendants} sub-pages" if descendants > 0 else ""
    return await _store(
        ctx,
        operation_type="archive_page",
        page_id=args.page_id,
        operations=[_dump(ArchivePageOp(op="archive_page", page_id=args.page_id))],
        summary=f"Archive “{page.title}”{suffix}",
        preview=ChangesetPreview(page_title=page.title),
    )


def build_write_tools() -> list[ToolSpec[Any, Any]]:
    """Write tools: editor role, approval required, MCP scope ``propose``."""
    common: dict[str, Any] = {
        "output_model": ChangesetRef,
        "permission": PermissionClass.WRITE,
        "min_role": Role.EDITOR,
        "requires_approval": True,
        "mcp_scope": "propose",
        "idempotent": True,
        "timeout_seconds": 40.0,
    }
    return [
        ToolSpec(
            name="create_page",
            description=(
                "Propose a new page (optionally under a parent) with markdown content. "
                "Creates a pending changeset; nothing changes until the user approves."
            ),
            input_model=CreatePageInput,
            handler=create_page,
            **common,
        ),
        ToolSpec(
            name="prepare_page_changes",
            description=(
                "Propose block-level edits (insert, update, delete) to a page. Use block ids "
                "and fingerprints from get_page_blocks. Creates a pending changeset."
            ),
            input_model=PreparePageChangesInput,
            handler=prepare_page_changes,
            **common,
        ),
        ToolSpec(
            name="append_to_page",
            description=(
                "Propose adding markdown content at the end of a page (or after a block). "
                "Creates a pending changeset."
            ),
            input_model=AppendToPageInput,
            handler=append_to_page,
            **common,
        ),
        ToolSpec(
            name="rename_page",
            description="Propose a new title for a page. Creates a pending changeset.",
            input_model=RenamePageInput,
            handler=rename_page,
            **common,
        ),
        ToolSpec(
            name="move_page",
            description="Propose moving a page below another page or to the top level.",
            input_model=MovePageInput,
            handler=move_page,
            **common,
        ),
        ToolSpec(
            name="archive_page",
            description="Propose archiving a page and its sub-pages (undoable).",
            input_model=ArchivePageInput,
            handler=archive_page,
            **common,
        ),
    ]
