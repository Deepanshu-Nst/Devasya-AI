from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, ForeignKeyConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from devasya_api.db.base import Base


class PageDocument(Base):
    """Document metadata. ``yjs_state`` is deliberately not mapped.

    ``devasya_app`` has no SELECT privilege on the Yjs bytes (only the collab service reads
    them), so mapping the column would make every ORM select fail.
    """

    __tablename__ = "page_documents"
    __table_args__ = (
        ForeignKeyConstraint(["workspace_id", "page_id"], ["pages.workspace_id", "pages.id"]),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column()
    page_id: Mapped[UUID] = mapped_column(unique=True)
    version: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
