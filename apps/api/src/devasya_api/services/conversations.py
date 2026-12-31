"""Conversations, messages and citations (private to the creator via RLS).

Every function takes a tenant session (``app.user_id`` set). Writes use Core statements with
the exact column lists ``devasya_app`` is granted. Content, questions and answers are never
logged here.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import case, delete, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.core.errors import AppError, NotFoundError
from devasya_api.db.models import (
    AgentRun,
    Block,
    Conversation,
    Message,
    MessageCitation,
    Page,
)
from devasya_api.domain.ask import (
    Citation,
    ConversationDetail,
    ConversationSummary,
    web_sources_of,
)
from devasya_api.domain.ask import Message as MessageOut
from devasya_api.domain.roles import Permission
from devasya_api.domain.schemas import Paginated
from devasya_api.domain.search import citation_route
from devasya_api.services.access import require_permission
from devasya_api.services.conversation_titles import (
    heuristic_title,
    is_automatic_title,
)
from devasya_api.services.pagination import decode_time_cursor, encode_cursor

MAX_MESSAGES = 200


@dataclass(frozen=True, slots=True)
class NewCitation:
    label: str
    ordinal: int
    page_id: UUID
    block_id: UUID | None
    source_block_id: str | None
    source_revision: int
    page_title: str
    heading_path: list[str]
    excerpt: str


@dataclass(frozen=True, slots=True)
class TurnIds:
    conversation_id: UUID
    user_message_id: UUID
    assistant_message_id: UUID
    # No completed answer existed yet and the title is still automatic: once this turn's
    # answer is stored, a generated title may replace the heuristic one.
    needs_title: bool = False


def _summary(row: Any) -> ConversationSummary:
    return ConversationSummary(
        id=row.id, title=row.title, created_at=row.created_at, updated_at=row.updated_at
    )


async def create_conversation(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, title: str
) -> ConversationSummary:
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    row = (
        await session.execute(
            insert(Conversation)
            .values(id=uuid4(), workspace_id=workspace_id, user_id=user_id, title=title)
            .returning(
                Conversation.id,
                Conversation.title,
                Conversation.created_at,
                Conversation.updated_at,
            )
        )
    ).one()
    return _summary(row)


async def list_conversations(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, limit: int, cursor: str | None
) -> Paginated[ConversationSummary]:
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    stmt = (
        select(Conversation)
        .where(Conversation.workspace_id == workspace_id, Conversation.user_id == user_id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(limit + 1)
    )
    if cursor:
        ts, row_id = decode_time_cursor(cursor)
        stmt = stmt.where(
            (Conversation.updated_at < ts)
            | ((Conversation.updated_at == ts) & (Conversation.id < row_id))
        )
    rows = list((await session.execute(stmt)).scalars())
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_cursor(rows[-1].updated_at, rows[-1].id)
    return Paginated[ConversationSummary](
        items=[_summary(r) for r in rows], next_cursor=next_cursor
    )


async def _owned(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, conversation_id: UUID
) -> Conversation:
    await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    row = (
        await session.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == workspace_id,
                Conversation.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Conversation not found.")
    return row


async def expire_interrupted(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, max_age_seconds: float
) -> int:
    """Mark the caller's assistant messages stuck in ``streaming``/``pending`` as failed.

    A generation that outlived ``max_age_seconds`` was interrupted (crash or restart): the
    final update never ran. Lazy recovery, run under RLS so only the caller's rows can match.
    """
    result = await session.execute(
        update(Message)
        .where(
            Message.workspace_id == workspace_id,
            Message.user_id == user_id,
            Message.role == "assistant",
            Message.status.in_(("streaming", "pending")),
            Message.created_at < func.now() - timedelta(seconds=max_age_seconds),
        )
        .values(status="failed", error_code="interrupted", completed_at=func.now())
    )
    return int(result.rowcount)  # type: ignore[attr-defined]


async def load_turns(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    conversation_id: UUID,
    max_turns: int,
) -> list[tuple[str, str]]:
    """The last completed ``(question, answer)`` pairs of this conversation, oldest first."""
    if max_turns <= 0:
        return []
    rows = (
        await session.execute(
            select(Message.role, Message.content, Message.status)
            .where(
                Message.workspace_id == workspace_id,
                Message.conversation_id == conversation_id,
                Message.user_id == user_id,
            )
            .order_by(
                Message.created_at.desc(),
                case((Message.role == "user", 0), else_=1).desc(),
                Message.id.desc(),
            )
            .limit(max_turns * 4 + 2)
        )
    ).all()
    turns: list[tuple[str, str]] = []
    question: str | None = None
    for role, content, status in reversed(rows):
        if role == "user":
            question = content
        elif question is not None and status == "completed":
            turns.append((question, content))
            question = None
        else:
            question = None
    return turns[-max_turns:]


async def get_conversation(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    conversation_id: UUID,
    stale_after_seconds: float | None = None,
) -> ConversationDetail:
    conversation = await _owned(session, user_id, workspace_id, conversation_id)
    if stale_after_seconds is not None:
        await expire_interrupted(session, user_id, workspace_id, stale_after_seconds)
    messages = await load_messages(session, workspace_id, conversation_id, None)
    return ConversationDetail(conversation=_summary(conversation), messages=messages)


async def delete_conversation(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, conversation_id: UUID
) -> None:
    await _owned(session, user_id, workspace_id, conversation_id)
    await session.execute(
        delete(Conversation).where(
            Conversation.id == conversation_id, Conversation.workspace_id == workspace_id
        )
    )


async def assert_can_ask(
    session: AsyncSession, user_id: UUID, workspace_id: UUID, conversation_id: UUID | None
) -> None:
    """404 for non-members and for conversations that are not the caller's."""
    if conversation_id is None:
        await require_permission(session, user_id, workspace_id, Permission.READ_WORKSPACE)
    else:
        await _owned(session, user_id, workspace_id, conversation_id)


async def start_turn(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    conversation_id: UUID | None,
    question: str,
) -> TurnIds:
    """Create (or reuse) the conversation, the completed user message and a streaming reply.

    A new or untitled conversation gets :func:`heuristic_title` of the question.
    """
    title = heuristic_title(question)
    needs_title = True
    if conversation_id is None:
        conversation_id = (await create_conversation(session, user_id, workspace_id, title)).id
    else:
        existing = await _owned(session, user_id, workspace_id, conversation_id)
        if not existing.title:
            await session.execute(
                update(Conversation).where(Conversation.id == conversation_id).values(title=title)
            )
        elif await _has_completed_answer(session, conversation_id):
            needs_title = False
        else:
            first = await _first_user_message(session, conversation_id)
            needs_title = is_automatic_title(existing.title, first or question)
    now = datetime.now(UTC)
    user_message_id, assistant_message_id = uuid4(), uuid4()
    common = {
        "conversation_id": conversation_id,
        "workspace_id": workspace_id,
        "user_id": user_id,
    }
    await session.execute(
        insert(Message).values(
            id=user_message_id,
            role="user",
            content=question,
            status="completed",
            completed_at=now,
            **common,
        )
    )
    await session.execute(
        insert(Message).values(
            id=assistant_message_id, role="assistant", content="", status="streaming", **common
        )
    )
    await _touch(session, conversation_id)
    return TurnIds(conversation_id, user_message_id, assistant_message_id, needs_title)


async def _has_completed_answer(session: AsyncSession, conversation_id: UUID) -> bool:
    found = await session.execute(
        select(Message.id)
        .where(
            Message.conversation_id == conversation_id,
            Message.role == "assistant",
            Message.status == "completed",
        )
        .limit(1)
    )
    return found.first() is not None


async def _first_user_message(session: AsyncSession, conversation_id: UUID) -> str | None:
    content: str | None = (
        await session.execute(
            select(Message.content)
            .where(Message.conversation_id == conversation_id, Message.role == "user")
            .order_by(Message.created_at, Message.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    return content


async def apply_generated_title(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    conversation_id: UUID,
    title: str,
) -> bool:
    """Replace the conversation title with a generated one while it is still automatic.

    Same checks as every conversation read (membership, ownership, RLS). A title the user
    chose is kept; the update is conditional on the title read here, so a concurrent change
    wins. Returns whether the title changed.
    """
    try:
        conversation = await _owned(session, user_id, workspace_id, conversation_id)
    except AppError:  # not a member any more, or the conversation is gone
        return False
    current = conversation.title
    if title == current:
        return False
    first = await _first_user_message(session, conversation_id)
    if not is_automatic_title(current, first):
        return False
    result = await session.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id, Conversation.title == current)
        .values(title=title)
    )
    return int(result.rowcount) == 1  # type: ignore[attr-defined]


async def _touch(session: AsyncSession, conversation_id: UUID) -> None:
    """Bump ``updated_at`` (the BEFORE UPDATE trigger sets it)."""
    await session.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(title=Conversation.title)
    )


async def finish_assistant(
    session: AsyncSession,
    *,
    user_id: UUID,
    workspace_id: UUID,
    ids: TurnIds,
    status: str,
    content: str,
    metadata: dict[str, Any],
    error_code: str | None = None,
    citations: Sequence[NewCitation] = (),
) -> MessageOut | None:
    """Final update of the assistant message; ``None`` if it already left ``streaming``."""
    updated = (
        await session.execute(
            update(Message)
            .where(Message.id == ids.assistant_message_id, Message.status == "streaming")
            .values(
                content=content,
                status=status,
                error_code=error_code,
                metadata_=metadata,
                completed_at=func.now(),
            )
            .returning(Message.id)
        )
    ).scalar_one_or_none()
    if updated is None:
        return None
    if citations:
        await _insert_citations(session, user_id, workspace_id, ids, citations)
    await _touch(session, ids.conversation_id)
    loaded = await load_messages(
        session, workspace_id, ids.conversation_id, [ids.assistant_message_id]
    )
    return loaded[0]


async def _insert_citations(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    ids: TurnIds,
    citations: Sequence[NewCitation],
) -> None:
    page_ids = {c.page_id for c in citations}
    live_pages = set(
        (await session.execute(select(Page.id).where(Page.id.in_(page_ids)))).scalars()
    )
    block_ids = {c.block_id for c in citations if c.block_id is not None}
    live_blocks = (
        set((await session.execute(select(Block.id).where(Block.id.in_(block_ids)))).scalars())
        if block_ids
        else set()
    )
    rows: list[dict[str, Any]] = [
        {
            "id": uuid4(),
            "message_id": ids.assistant_message_id,
            "conversation_id": ids.conversation_id,
            "workspace_id": workspace_id,
            "user_id": user_id,
            "ref_label": c.label,
            "ordinal": c.ordinal,
            "page_id": c.page_id,
            "block_id": c.block_id if c.block_id in live_blocks else None,
            "source_block_id": c.source_block_id,
            "source_revision": c.source_revision,
            "page_title": c.page_title[:500],
            "heading_path": c.heading_path,
            "excerpt": c.excerpt,
            "metadata_": {},
        }
        for c in citations
        if c.page_id in live_pages  # a page deleted mid-request cannot be cited
    ]
    if rows:
        await session.execute(insert(MessageCitation), rows)


async def load_messages(
    session: AsyncSession,
    workspace_id: UUID,
    conversation_id: UUID,
    message_ids: Sequence[UUID] | None,
) -> list[MessageOut]:
    stmt = (
        select(Message)
        .where(Message.workspace_id == workspace_id, Message.conversation_id == conversation_id)
        .order_by(
            Message.created_at,
            # A turn's two messages share one transaction timestamp: the question comes first.
            case((Message.role == "user", 0), else_=1),
            Message.id,
        )
        .limit(MAX_MESSAGES)
    )
    if message_ids is not None:
        stmt = stmt.where(Message.id.in_(message_ids))
    messages = list((await session.execute(stmt)).scalars())
    if not messages:
        return []
    cites = list(
        (
            await session.execute(
                select(MessageCitation)
                .where(MessageCitation.message_id.in_([m.id for m in messages]))
                .order_by(MessageCitation.message_id, MessageCitation.ordinal)
            )
        ).scalars()
    )
    available: set[UUID] = set()
    if cites:
        available = set(
            (
                await session.execute(
                    select(Page.id).where(
                        Page.workspace_id == workspace_id,
                        Page.id.in_({c.page_id for c in cites}),
                        Page.archived_at.is_(None),
                    )
                )
            ).scalars()
        )
    by_message: dict[UUID, list[Citation]] = {}
    for c in cites:
        by_message.setdefault(c.message_id, []).append(
            Citation(
                ref=c.ref_label,
                ordinal=c.ordinal,
                page_id=c.page_id,
                block_id=c.block_id,
                source_block_id=c.source_block_id,
                source_revision=c.source_revision,
                page_title=c.page_title,
                heading_path=list(c.heading_path),
                excerpt=c.excerpt,
                route=citation_route(workspace_id, c.page_id, c.source_block_id),
                available=c.page_id in available,
            )
        )
    return [
        MessageOut(
            id=m.id,
            role=m.role,
            content=m.content,
            status=m.status,
            error_code=m.error_code,
            created_at=m.created_at,
            completed_at=m.completed_at,
            citations=by_message.get(m.id, []),
            metadata=dict(m.metadata_ or {}),
            web_sources=web_sources_of(m.metadata_),
        )
        for m in messages
    ]


MAX_ACTION_TEXT_CHARS = 2000


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


async def record_action(
    session: AsyncSession,
    *,
    user_id: UUID,
    workspace_id: UUID,
    conversation_id: UUID | None,
    text: str,
    action: str,
    page_id: UUID | None,
    run_id: UUID | None,
    original_text: str | None = None,
) -> tuple[UUID, MessageOut, MessageOut]:
    """Add a completed user message and an assistant "action" message to a conversation.

    ``capture`` needs ``page_id`` (a live page of the workspace) and edit access, like the
    capture itself; ``task`` needs ``run_id``
    (a run of the workspace started by the caller). RLS applies to both lookups, so a page
    or run the caller cannot see is reported as not found. The assistant text is written
    here from stored titles; nothing the client sends becomes assistant content.
    ``original_text`` (what speech recognition heard, when the user corrected it) is kept
    in the user message's metadata only when it differs from ``text``.
    """
    await assert_can_ask(session, user_id, workspace_id, conversation_id)
    meta: dict[str, Any]
    if action == "capture":
        # Only someone who can create pages can have saved one (captures need EDIT_PAGES).
        await require_permission(session, user_id, workspace_id, Permission.EDIT_PAGES)
        if page_id is None:
            raise AppError(
                "page_id is required for a capture.", code="validation_error", status_code=422
            )
        page = (
            await session.execute(
                select(Page.id, Page.title).where(
                    Page.id == page_id,
                    Page.workspace_id == workspace_id,
                    Page.archived_at.is_(None),
                )
            )
        ).one_or_none()
        if page is None:
            raise NotFoundError("Page not found.")
        title = page.title or "Untitled"
        content = f"Saved as a page: {title}."
        meta = {"type": "capture", "page_id": str(page.id), "title": title}
    elif action == "task":
        if run_id is None:
            raise AppError(
                "run_id is required for a task.", code="validation_error", status_code=422
            )
        run = (
            await session.execute(
                select(AgentRun.id, AgentRun.request).where(
                    AgentRun.id == run_id,
                    AgentRun.workspace_id == workspace_id,
                    AgentRun.user_id == user_id,
                )
            )
        ).one_or_none()
        if run is None:
            raise NotFoundError("Task not found.")
        title = _clip(run.request.splitlines()[0] if run.request else "", 120)
        content = "Started a task. Any change it proposes waits for your review."
        meta = {"type": "task", "run_id": str(run.id), "title": title}
    else:  # pragma: no cover - the request schema restricts the value
        raise AppError("Unknown action.", code="validation_error", status_code=422)

    stored_text = _clip(text, MAX_ACTION_TEXT_CHARS)
    ids = await start_turn(session, user_id, workspace_id, conversation_id, stored_text)
    heard = _clip(original_text.strip(), MAX_ACTION_TEXT_CHARS) if original_text else ""
    if heard and heard != stored_text.strip():
        await session.execute(
            update(Message)
            .where(Message.id == ids.user_message_id)
            .values(metadata_={"original_text": heard})
        )
    assistant = await finish_assistant(
        session,
        user_id=user_id,
        workspace_id=workspace_id,
        ids=ids,
        status="completed",
        content=content,
        metadata={"kind": "action", "action": meta},
    )
    assert assistant is not None  # noqa: S101 - created as streaming just above
    [user_message] = await load_messages(
        session, workspace_id, ids.conversation_id, [ids.user_message_id]
    )
    return ids.conversation_id, user_message, assistant
