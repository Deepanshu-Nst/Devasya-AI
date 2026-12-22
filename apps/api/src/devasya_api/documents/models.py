"""Response models of the collab document service (contract section 3)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SnapshotBlock(BaseModel):
    model_config = ConfigDict(extra="ignore")

    block_id: str
    type: str
    text: str = ""
    props: dict[str, Any] = Field(default_factory=dict)
    depth: int = 0
    parent_block_id: str | None = None
    fingerprint: str
    rich: bool = False


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="ignore")

    revision: int
    blocks: list[SnapshotBlock]


ConflictReason = Literal["missing", "changed", "anchor_missing", "duplicate_id", "invalid"]


class ApplyConflict(BaseModel):
    model_config = ConfigDict(extra="ignore")

    index: int
    block_id: str | None = None
    reason: ConflictReason


class ApplyResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: Literal["applied", "already_applied", "conflict"]
    revision: int | None = None
    inverse_operations: list[dict[str, Any]] | None = None
    conflicts: list[ApplyConflict] = Field(default_factory=list)
