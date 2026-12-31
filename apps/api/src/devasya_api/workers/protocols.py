"""Task queue interface."""

from __future__ import annotations

from typing import Any, Protocol


class TaskQueue(Protocol):
    """Durable task queue."""

    async def enqueue(self, task_name: str, payload: dict[str, Any]) -> str:
        """Enqueue a task and return its job id."""
        ...
