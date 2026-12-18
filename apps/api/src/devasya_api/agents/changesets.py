"""Changeset concepts. AI output is always a proposal, never a direct write."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


class ChangesetStatus(StrEnum):
    """Lifecycle: proposed -> approved|rejected; approved -> applied; applied -> reverted."""

    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    APPLIED = "applied"
    REVERTED = "reverted"


class ProposedChange(BaseModel):
    """One proposed modification to a target entity, with the data needed to undo it."""

    id: UUID
    target_type: str
    target_id: UUID | None = None
    operation: str = Field(description="e.g. create, update, delete")
    payload: dict[str, Any]
    inverse_payload: dict[str, Any] | None = Field(
        default=None, description="Data required to revert the change after it is applied."
    )
    rationale: str | None = None


class Changeset(BaseModel):
    """A group of proposed changes that is approved, applied and reverted as a unit."""

    id: UUID
    workspace_id: UUID
    status: ChangesetStatus = ChangesetStatus.PROPOSED
    changes: list[ProposedChange]
    created_at: datetime
    decided_by: UUID | None = None
