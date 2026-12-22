"""Truthful final outcome of a finished agent graph (M9).

A graph that reaches its end node has not necessarily done anything useful: every planned
step may have failed (for example because the document service is unavailable). The run's
persisted status must reflect that:

* every executed step failed and nothing was proposed → ``failed`` (``all_steps_failed``);
* some steps failed → ``completed`` with ``outcome = "partial"``;
* otherwise → ``completed`` with ``outcome = "succeeded"``.

Works for the single-agent ``plan`` (list of steps with ``status`` done/failed/…) and the
supervisor's ``subtasks`` (key → ``{"status": done/failed/skipped/…}``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

ALL_STEPS_FAILED = "all_steps_failed"

# User-facing explanations for step failure codes (no internals, no secrets).
_REASONS: dict[str, str] = {
    "document_service_unavailable": (
        "Devasya could not open your pages because the document service is unavailable."
    ),
    "page_not_found": "A page the task needed no longer exists.",
    "forbidden": "You do not have permission to change that page.",
    "invalid_arguments": "The agent could not prepare a valid change.",
    "tool_timeout": "A step took too long and was stopped.",
    "not_found": "Something the task referred to could not be found.",
}


@dataclass(frozen=True, slots=True)
class StepOutcome:
    done: int
    failed: int
    not_run: int
    error_codes: tuple[str, ...]
    proposed: int

    @property
    def outcome(self) -> Literal["succeeded", "partial", "failed"]:
        if self.failed and not self.done and not self.proposed:
            return "failed"
        if self.failed:
            return "partial"
        return "succeeded"

    def as_result(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "steps": {"done": self.done, "failed": self.failed, "not_run": self.not_run},
        }

    def failure_message(self) -> str:
        reasons = [_REASONS.get(code, "") for code in dict.fromkeys(self.error_codes)]
        detail = " ".join(r for r in reasons if r)
        noun = "step" if self.failed == 1 else "steps"
        base = f"None of the task's {noun} succeeded ({self.failed} failed)."
        return f"{base} {detail}".strip()


def _steps(values: dict[str, Any]) -> list[dict[str, Any]]:
    subtasks = values.get("subtasks")
    if isinstance(subtasks, dict) and subtasks:
        return [dict(v) for v in subtasks.values() if isinstance(v, dict)]
    plan = values.get("plan")
    if isinstance(plan, list):
        return [dict(p) for p in plan if isinstance(p, dict)]
    return []


def step_outcome(values: dict[str, Any]) -> StepOutcome:
    steps = _steps(values)
    done = sum(1 for s in steps if s.get("status") == "done")
    failed = [s for s in steps if s.get("status") == "failed"]
    codes = tuple(str(s.get("error_code")) for s in failed if s.get("error_code"))
    proposed = len(values.get("changeset_ids") or [])
    return StepOutcome(
        done=done,
        failed=len(failed),
        not_run=len(steps) - done - len(failed),
        error_codes=codes,
        proposed=proposed,
    )
