"""Workflow templates: the supervisor plan of the fixed workflows.

``research``, ``plan_execute`` and ``maintenance`` have a fixed decomposition (no LLM call
for the supervisor). ``complex`` asks the supervisor LLM for a ``SupervisorPlan``. In
``plan_execute`` the planning subtask is *expanded*: when it finishes, its ``TaskPlan``
becomes execution subtasks with the plan's dependencies.
"""

from __future__ import annotations

from typing import Any

from devasya_api.agents.multi.dag import PlanError, validate_dag
from devasya_api.agents.multi.messages import Subtask, SupervisorPlan, TaskPlan

MULTI_AGENT_WORKFLOWS = ("research", "plan_execute", "maintenance", "complex")
EXPAND_EXECUTION = "execution"
EXECUTION_PREFIX = "x-"


def template_plan(workflow: str, context: dict[str, Any]) -> SupervisorPlan | None:
    """The fixed plan of ``workflow``; ``None`` for ``complex`` (LLM decomposition)."""
    if workflow == "research":
        return SupervisorPlan(
            subtasks=[
                Subtask(key="research", agent="research", title="Gather evidence"),
                Subtask(
                    key="knowledge",
                    agent="knowledge",
                    title="Relate findings to existing pages",
                    depends_on=["research"],
                ),
            ],
            rationale="research -> knowledge -> verification",
        )
    if workflow == "plan_execute":
        return SupervisorPlan(
            subtasks=[
                Subtask(
                    key="plan",
                    agent="planning",
                    title="Plan the objective",
                    inputs={"expand": EXPAND_EXECUTION},
                )
            ],
            rationale="planning -> execution by dependency -> verification -> approval",
        )
    if workflow == "maintenance":
        page_id = context.get("page_id")
        if not page_id:
            raise PlanError("the maintenance workflow needs a page_id")
        return SupervisorPlan(
            subtasks=[
                Subtask(
                    key="maintain",
                    agent="knowledge",
                    title="Process the page's new content",
                    inputs={"page_id": str(page_id), "mode": "maintenance"},
                )
            ],
            rationale="knowledge (page, graph, duplicates, contradictions) -> verification",
        )
    if workflow == "complex":
        return None
    raise PlanError(f"unknown workflow {workflow[:40]!r}")


def check_plan(plan: SupervisorPlan, *, max_subtasks: int) -> list[str]:
    """Validate a supervisor plan; returns the topological order."""
    return validate_dag(
        [(s.key, s.depends_on) for s in plan.subtasks],
        max_nodes=max_subtasks,
    )


def expand_execution(
    plan: TaskPlan, *, parent_key: str, existing: frozenset[str], max_total: int
) -> list[Subtask]:
    """Execution subtasks for the tasks of ``plan`` (each depends on the planning subtask
    and on the execution subtasks of its own dependencies)."""
    keys = {t.key: f"{EXECUTION_PREFIX}{t.key}" for t in plan.tasks}
    out = [
        Subtask(
            key=keys[t.key],
            agent="execution",
            title=t.title,
            depends_on=[parent_key, *(keys[d] for d in t.depends_on if d in keys)],
            inputs={"task": t.title, **({"tool_hint": t.tool} if t.tool else {})},
        )
        for t in plan.tasks
    ]
    if len(existing) + len(out) > max_total:
        raise PlanError(
            f"the plan would create {len(existing) + len(out)} subtasks; at most {max_total}"
        )
    validate_dag(
        [(s.key, s.depends_on) for s in out], max_nodes=max_total, known=frozenset(existing)
    )
    return out


def check_task_plan(plan: TaskPlan, *, max_tasks: int) -> None:
    """Structural checks of a planning agent's output (used for its repair attempt)."""
    keys = [t.key for t in plan.tasks]
    unknown = [d for t in plan.tasks for d in t.depends_on if d not in keys]
    if unknown:
        raise PlanError(f"task depends on unknown task {unknown[0][:30]!r}")
    validate_dag([(t.key, t.depends_on) for t in plan.tasks], max_nodes=max_tasks)
