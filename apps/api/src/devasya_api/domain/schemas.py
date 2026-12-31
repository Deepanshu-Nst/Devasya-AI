"""Request and response schemas (m2-integration-contract.md section 4)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from devasya_api.domain.roles import Role

WorkspaceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
PageTitle = Annotated[str, StringConstraints(max_length=500)]
PageIcon = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class _Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class _Request(BaseModel):
    # Unknown fields (for example a workspace_id in the body) are rejected, never ignored.
    model_config = ConfigDict(extra="forbid")


class UserProfile(_Response):
    id: UUID
    email: str | None
    display_name: str | None
    avatar_url: str | None


class WorkspaceSummary(_Response):
    id: UUID
    name: str
    slug: str
    is_personal: bool
    is_sample: bool = False
    role: Role
    created_at: datetime
    updated_at: datetime


class MeResponse(_Response):
    user: UserProfile
    workspaces: list[WorkspaceSummary]
    default_workspace_id: UUID | None


PageOrigin = Literal["capture", "import", "sample"]


class PageNode(_Response):
    id: UUID
    workspace_id: UUID
    parent_page_id: UUID | None
    title: str
    icon: str | None
    position: int
    has_children: bool
    created_at: datetime
    updated_at: datetime
    origin: PageOrigin | None = None


class Ancestor(_Response):
    id: UUID
    title: str
    icon: str | None


class PageDetail(PageNode):
    created_by: UUID
    archived_at: datetime | None
    ancestors: list[Ancestor]
    document_name: str
    can_edit: bool


class RecentPage(_Response):
    id: UUID
    workspace_id: UUID
    parent_page_id: UUID | None
    title: str
    icon: str | None
    origin: PageOrigin | None
    created_at: datetime
    updated_at: datetime


class RecentPages(BaseModel):
    items: list[RecentPage]


class Paginated[T](BaseModel):
    items: list[T]
    next_cursor: str | None


class WorkspaceCreate(_Request):
    name: WorkspaceName


class PageCreate(_Request):
    title: PageTitle = ""
    icon: PageIcon | None = None
    parent_page_id: UUID | None = None
    after_page_id: UUID | None = None


class PageMove(_Request):
    parent_page_id: UUID | None
    after_page_id: UUID | None = None
    before_page_id: UUID | None = None


class PageUpdate(_Request):
    title: PageTitle | None = None
    icon: PageIcon | None = None
    move: PageMove | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one of title, icon, move is required")
        if "title" in self.model_fields_set and self.title is None:
            raise ValueError("title cannot be null")
        if "move" in self.model_fields_set and self.move is None:
            raise ValueError("move cannot be null")
        return self


__all__ = [
    "Ancestor",
    "MeResponse",
    "PageCreate",
    "PageDetail",
    "PageMove",
    "PageNode",
    "PageUpdate",
    "Paginated",
    "UserProfile",
    "WorkspaceCreate",
    "WorkspaceSummary",
]
