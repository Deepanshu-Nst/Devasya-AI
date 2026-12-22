"""``voice_sessions`` rows (metadata and latency metrics only; never audio or transcript text)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, insert, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from devasya_api.ask.pipeline import tenant_transaction
from devasya_api.db.models.voice import VoiceSession

MAX_STORED_TURNS = 40


async def create_row(
    factory: async_sessionmaker[AsyncSession],
    *,
    session_id: UUID,
    user_id: UUID,
    workspace_id: UUID,
    conversation_id: UUID | None,
    mode: str,
    asr_provider: str,
    tts_provider: str,
) -> None:
    async with tenant_transaction(factory, user_id) as session:
        # Core insert: devasya_app has column-level INSERT on exactly these columns.
        await session.execute(
            insert(VoiceSession).values(
                id=session_id,
                workspace_id=workspace_id,
                user_id=user_id,
                conversation_id=conversation_id,
                mode=mode,
                asr_provider=asr_provider,
                tts_provider=tts_provider,
            )
        )


async def finish_row(
    factory: async_sessionmaker[AsyncSession],
    *,
    session_id: UUID,
    user_id: UUID,
    reason: str,
    turns: int,
    metrics: dict[str, Any],
    failed: bool,
    conversation_id: UUID | None,
) -> None:
    async with tenant_transaction(factory, user_id) as session:
        await session.execute(
            update(VoiceSession)
            .where(VoiceSession.id == session_id, VoiceSession.status == "active")
            .values(
                status="failed" if failed else "ended",
                end_reason=reason,
                turns=turns,
                metrics=metrics,
                conversation_id=conversation_id,
                ended_at=func.now(),
            )
        )
