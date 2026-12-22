"""Run limits, usage accounting and the errors that end a run.

``Meter`` is the single place where limits are enforced. Nodes load it from the checkpointed
state, charge it before doing work, and write ``snapshot()`` back into the state, so counters
survive a worker crash. After a user-requested retry the counters keep growing, but limits
apply to the growth since ``window_start`` (a fresh budget for the retried attempt).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from devasya_api.core.config import Settings
from devasya_api.domain.agents import RunLimits

COUNTERS = (
    "steps",
    "tool_calls",
    "llm_calls",
    "prompt_tokens",
    "completion_tokens",
    "external_calls",
)


class AgentRunError(Exception):
    """A run-ending failure with a stable code (stored as ``agent_runs.error_code``)."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class LimitReachedError(AgentRunError):
    """A configured limit stopped the run. ``limit`` is the event payload value."""

    def __init__(self, limit: str) -> None:
        super().__init__(
            f"limit_{limit}", f"The agent stopped: the {limit.replace('_', ' ')} limit was reached."
        )
        self.limit = limit


class RunCancelledError(Exception):
    """The user cancelled the run."""


class LeaseLostError(Exception):
    """Another worker owns the run now; this worker stops without writing anything."""


def limits_from_settings(settings: Settings) -> RunLimits:
    return RunLimits(
        max_steps=settings.agent_max_steps,
        max_tool_calls=settings.agent_max_tool_calls,
        max_llm_calls=settings.agent_max_llm_calls,
        token_budget=settings.agent_token_budget,
        max_external_calls=settings.agent_max_external_calls,
        timeout_seconds=settings.agent_timeout_seconds,
        max_retries=settings.agent_max_retries,
    )


@dataclass(slots=True)
class Meter:
    """Mutable counters plus the limits they are checked against."""

    limits: RunLimits
    deadline_at: datetime | None
    counters: dict[str, int]
    window_start: dict[str, int]

    @classmethod
    def new(cls, limits: RunLimits, deadline_at: datetime | None) -> Meter:
        return cls(limits, deadline_at, dict.fromkeys(COUNTERS, 0), dict.fromkeys(COUNTERS, 0))

    def load(self, usage: dict[str, Any] | None) -> None:
        """Replace counters with the checkpointed values."""
        data = usage or {}
        for key in COUNTERS:
            value = data.get(key, 0)
            self.counters[key] = value if isinstance(value, int) else 0

    def snapshot(self) -> dict[str, int]:
        return dict(self.counters)

    def used(self, key: str) -> int:
        return max(0, self.counters[key] - self.window_start.get(key, 0))

    def check_deadline(self, now: datetime | None = None) -> None:
        if self.deadline_at is not None and (now or datetime.now(UTC)) >= self.deadline_at:
            raise LimitReachedError("timeout")

    def charge_step(self) -> None:
        if self.used("steps") + 1 > self.limits.max_steps:
            raise LimitReachedError("steps")
        self.counters["steps"] += 1

    def charge_tool_call(self, *, external: bool) -> None:
        if self.used("tool_calls") + 1 > self.limits.max_tool_calls:
            raise LimitReachedError("tool_calls")
        if external and self.used("external_calls") + 1 > self.limits.max_external_calls:
            raise LimitReachedError("external_calls")
        self.counters["tool_calls"] += 1
        if external:
            self.counters["external_calls"] += 1

    def check_llm(self) -> None:
        """Before every provider request (retries included)."""
        self.check_deadline()
        if self.used("llm_calls") + 1 > self.limits.max_llm_calls:
            raise LimitReachedError("llm_calls")
        if self.used("prompt_tokens") + self.used("completion_tokens") >= self.limits.token_budget:
            raise LimitReachedError("token_budget")
        self.counters["llm_calls"] += 1

    def add_tokens(self, prompt: int, completion: int) -> None:
        self.counters["prompt_tokens"] += max(prompt, 0)
        self.counters["completion_tokens"] += max(completion, 0)
