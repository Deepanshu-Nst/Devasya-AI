"""M5 voice sessions (migration 0006): metadata and latency metrics only, never audio."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, Integer, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from devasya_api.db.base import Base

_TS = DateTime(timezone=True)


class VoiceSession(Base):
    __tablename__ = "voice_sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column()
    user_id: Mapped[UUID] = mapped_column()
    conversation_id: Mapped[UUID | None] = mapped_column()
    mode: Mapped[str] = mapped_column(Text, server_default=text("'ask'"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    asr_provider: Mapped[str] = mapped_column(Text)
    tts_provider: Mapped[str] = mapped_column(Text)
    end_reason: Mapped[str | None] = mapped_column(Text)
    turns: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    started_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    ended_at: Mapped[datetime | None] = mapped_column(_TS)
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
