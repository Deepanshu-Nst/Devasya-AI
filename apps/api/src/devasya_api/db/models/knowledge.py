"""M3 knowledge tables (migration 0004)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from devasya_api.db.base import Base

EMBEDDING_DIMENSIONS = 384


class PageIndexStatus(Base):
    __tablename__ = "page_index_status"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "page_id"], ["pages.workspace_id", "pages.id"]),
    )

    page_id: Mapped[UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column()
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    projected_revision: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    indexed_revision: Mapped[int | None] = mapped_column(BigInteger)
    embedding_model: Mapped[str | None] = mapped_column(Text)
    block_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    embedded_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    failed_stage: Mapped[str | None] = mapped_column(Text)
    last_error: Mapped[str | None] = mapped_column(Text)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class BlockEmbedding(Base):
    __tablename__ = "block_embeddings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "page_id", "block_id"],
            ["blocks.workspace_id", "blocks.page_id", "blocks.id"],
        ),
    )

    block_id: Mapped[UUID] = mapped_column(primary_key=True)
    model_key: Mapped[str] = mapped_column(Text, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column()
    page_id: Mapped[UUID] = mapped_column()
    model_name: Mapped[str] = mapped_column(Text)
    model_revision: Mapped[str] = mapped_column(Text)
    dimensions: Mapped[int] = mapped_column(SmallInteger)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    content_hash: Mapped[bytes] = mapped_column(LargeBinary)
    source_revision: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
