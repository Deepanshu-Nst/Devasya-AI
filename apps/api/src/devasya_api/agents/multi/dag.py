"""Dependency graph of subtasks: validation and scheduling (pure functions)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

# Subtask states that end a subtask.
FINISHED = frozenset({"done", "failed", "skipped", "cancelled"})


class PlanError(ValueError):
    """A plan that cannot be executed (message is safe to show to the model for repair)."""


def validate_dag(
    nodes: Sequence[tuple[str, Sequence[str]]],
    *,
    max_nodes: int,
    known: frozenset[str] = frozenset(),
) -> list[str]:
    """Check keys are unique, dependencies exist (in ``nodes`` or ``known``), no cycles and
    at most ``max_nodes`` nodes. Returns a topological order (stable: input order first)."""
    if not nodes:
        raise PlanError("the plan has no subtasks")
    if len(nodes) > max_nodes:
        raise PlanError(f"at most {max_nodes} subtasks are allowed, got {len(nodes)}")
    keys = [k for k, _ in nodes]
    seen: set[str] = set()
    for key in keys:
        if key in seen or key in known:
            raise PlanError(f"duplicate subtask key {key[:40]!r}")
        seen.add(key)
    deps: dict[str, list[str]] = {}
    for key, depends_on in nodes:
        for dep in depends_on:
            if dep == key:
                raise PlanError(f"subtask {key[:40]!r} depends on itself")
            if dep not in seen and dep not in known:
                raise PlanError(f"subtask {key[:40]!r} depends on unknown {dep[:40]!r}")
        deps[key] = [d for d in depends_on if d in seen]
    order: list[str] = []
    state: dict[str, int] = {}  # 1 visiting, 2 done

    def visit(key: str, path: list[str]) -> None:
        mark = state.get(key)
        if mark == 2:
            return
        if mark == 1:
            cycle = " -> ".join([*path[path.index(key) :], key])
            raise PlanError(f"dependency cycle: {cycle[:200]}")
        state[key] = 1
        for dep in deps[key]:
            visit(dep, [*path, key])
        state[key] = 2
        order.append(key)

    for key in keys:
        visit(key, [])
    return order


def ready(subtasks: Mapping[str, Mapping[str, Any]], order: Sequence[str]) -> list[str]:
    """Pending subtasks whose dependencies are all ``done``, in plan order."""
    out = []
    for key in order:
        task = subtasks[key]
        if task["status"] != "pending":
            continue
        if all(subtasks[d]["status"] == "done" for d in task["depends_on"] if d in subtasks):
            out.append(key)
    return out


def blocked_by_failure(
    subtasks: Mapping[str, Mapping[str, Any]], order: Sequence[str]
) -> list[tuple[str, str]]:
    """Pending subtasks with a dependency that failed or was skipped: ``(key, dep)``."""
    out = []
    for key in order:
        task = subtasks[key]
        if task["status"] != "pending":
            continue
        for dep in task["depends_on"]:
            if subtasks.get(dep, {}).get("status") in ("failed", "skipped", "cancelled"):
                out.append((key, dep))
                break
    return out
