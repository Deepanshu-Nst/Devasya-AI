from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, ForeignKey, ForeignKeyConstraint, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from devasya_api.db.base import Base


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "parent_page_id"], ["pages.workspace_id", "pages.id"]
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    parent_page_id: Mapped[UUID | None] = mapped_column()
    title: Mapped[str] = mapped_column(Text, server_default=text("''"))
    icon: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # M9 (migration 0008): "capture", "import" or "sample"; NULL for editor/agent pages.
    origin: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
