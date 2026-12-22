"""Agent specifications: responsibility, permitted tools, output model, budgets, failures.

The tools an agent may use are ``spec.tools`` intersected with the tools the registry makes
available to the run user's *current* role for the ``agent`` origin (``resolve_scope``).
A tool that is not registered (for example the graph tools before M7 is deployed) is simply
not offered. Whatever an agent asks for, calls go through ``ToolRegistry.invoke``, which
checks the role again; write tools only create changesets that wait for approval.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel

from devasya_api.agents.multi.messages import OUTPUT_MODELS
from devasya_api.tools.registry import PermissionClass, ToolSpec

FailurePolicy = Literal["skip_dependents", "fail_run"]

# Every tool the role allows (execution agent); filtered by permission class below.
ALL_ROLE_TOOLS = "*"


@dataclass(frozen=True, slots=True)
class AgentSpec:
    name: str
    responsibility: str
    tools: tuple[str, ...]
    output_model: type[BaseModel] | None
    max_iterations: int
    max_tool_calls: int
    include_external_reads: bool = False
    on_failure: FailurePolicy = "skip_dependents"


AGENT_SPECS: dict[str, AgentSpec] = {
    "research": AgentSpec(
        name="research",
        responsibility=(
            "Gather evidence for the subtask from the workspace (and enabled external read "
            "tools). Report facts with the evidence labels that support them, and entities."
        ),
        tools=("search_workspace", "get_page", "get_page_blocks", "get_citations", "graph_search"),
        output_model=OUTPUT_MODELS["research"],
        max_iterations=5,
        max_tool_calls=4,
        include_external_reads=True,
    ),
    "knowledge": AgentSpec(
        name="knowledge",
        responsibility=(
            "Relate findings or a page to existing pages: related pages, duplicates, "
            "conflicting statements, and Living Page updates proposed as changesets."
        ),
        tools=(
            "search_workspace",
            "list_pages",
            "get_page",
            "get_page_blocks",
            "graph_search",
            "graph_neighbors",
            "append_to_page",
            "prepare_page_changes",
            "create_page",
        ),
        output_model=OUTPUT_MODELS["knowledge"],
        max_iterations=6,
        max_tool_calls=5,
    ),
    "planning": AgentSpec(
        name="planning",
        responsibility=(
            "Turn the objective into a bounded task plan with dependencies, blockers and "
            "missing information. Does not execute anything."
        ),
        tools=("search_workspace", "graph_search"),
        output_model=OUTPUT_MODELS["planning"],
        max_iterations=3,
        max_tool_calls=2,
    ),
    "execution": AgentSpec(
        name="execution",
        responsibility=(
            "Carry out one planned task with the permitted tools. Workspace changes are only "
            "proposed as changesets for human approval."
        ),
        tools=(ALL_ROLE_TOOLS,),
        output_model=OUTPUT_MODELS["execution"],
        max_iterations=4,
        max_tool_calls=3,
        include_external_reads=True,
    ),
    "verification": AgentSpec(
        name="verification",
        responsibility=(
            "Check the drafted answer: every cited label exists, cited blocks still exist, "
            "claims are supported by the evidence they cite. Requests one revision."
        ),
        tools=("get_citations",),
        output_model=None,
        max_iterations=1,
        max_tool_calls=1,
        on_failure="fail_run",
    ),
    "supervisor": AgentSpec(
        name="supervisor",
        responsibility="Decompose the request into typed subtasks with dependencies; route.",
        tools=(),
        output_model=None,
        max_iterations=1,
        max_tool_calls=0,
        on_failure="fail_run",
    ),
}

WORKER_AGENTS = ("research", "knowledge", "planning", "execution")

_EXTERNAL = (PermissionClass.EXTERNAL_READ,)


def permitted_tools(
    agent: str, role_tools: Iterable[str], registry_specs: Mapping[str, ToolSpec[Any, Any]]
) -> list[str]:
    """Names of the tools ``agent`` may use: its list intersected with the role's tools.

    ``registry_specs`` maps every role-available tool name to its spec (for permission
    classes). Execution gets every role tool except external writes (never automated here).
    """
    spec = AGENT_SPECS[agent]
    available = [t for t in role_tools if t in registry_specs]
    if ALL_ROLE_TOOLS in spec.tools:
        return sorted(
            t
            for t in available
            if registry_specs[t].permission is not PermissionClass.EXTERNAL_WRITE
        )
    out = [t for t in spec.tools if t in available]
    if spec.include_external_reads:
        out += sorted(
            t for t in available if registry_specs[t].permission in _EXTERNAL and t not in out
        )
    return out
