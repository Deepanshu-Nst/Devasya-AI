"""Agent runner interface."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from devasya_api.agents.changesets import Changeset


class AgentRunner(Protocol):
    """Runs an agent task and returns a proposed changeset (never applies it)."""

    async def run(self, *, workspace_id: UUID, user_id: UUID, instruction: str) -> Changeset: ...
