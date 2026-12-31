from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, ForeignKeyConstraint, Integer, LargeBinary, Text
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from devasya_api.db.base import Base


class Block(Base):
    """Rebuildable projection of the Yjs document (Yjs is canonical)."""

    __tablename__ = "blocks"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "page_id"], ["pages.workspace_id", "pages.id"]),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column()
    page_id: Mapped[UUID] = mapped_column()
    block_type: Mapped[str] = mapped_column(Text)
    parent_block_id: Mapped[UUID | None] = mapped_column()
    properties: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=sql_text("'{}'::jsonb")
    )
    position: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    source_revision: Mapped[int] = mapped_column(BigInteger, server_default=sql_text("0"))
    # M3 projection columns (migration 0004). Written by devasya_collab only.
    source_block_id: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text, server_default=sql_text("''"))
    heading_path: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql_text("'{}'"))
    heading_context: Mapped[str] = mapped_column(Text, server_default=sql_text("''"))
    depth: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    ordinal: Mapped[int] = mapped_column(Integer, server_default=sql_text("0"))
    content_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    search_vector: Mapped[str] = mapped_column(TSVECTOR, deferred=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()")
    )
