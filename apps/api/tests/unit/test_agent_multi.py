"""Unit tests of the M6 supervisor pieces: DAG validation, workflow templates, routing,
agent tool permissions, usage merging, verification and the typed message schemas."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from devasya_api.agents.multi.dag import PlanError, blocked_by_failure, ready, validate_dag
from devasya_api.agents.multi.graph import (
    SupervisorGraph,
    _max_usage,
    _merge,
    _plan_view,
    _remap_refs,
)
from devasya_api.agents.multi.messages import (
    AgentAction,
    ExecutionReport,
    Fact,
    KnowledgeReport,
    ResearchFindings,
    Subtask,
    SupervisorPlan,
    TaskPlan,
    VerificationReport,
)
from devasya_api.agents.multi.specs import AGENT_SPECS, permitted_tools
from devasya_api.agents.multi.verification import cited_labels, verify_draft
from devasya_api.agents.multi.workflows import (
    check_task_plan,
    expand_execution,
    template_plan,
)
from devasya_api.domain.agents import AgentRunCreate
from devasya_api.domain.roles import Role
from devasya_api.tools.registry import PermissionClass, ToolInput, ToolOutput, ToolSpec

# ------------------------------------------------------------------------------ DAG


def test_validate_dag_returns_topological_order() -> None:
    order = validate_dag([("c", ["a", "b"]), ("a", []), ("b", ["a"])], max_nodes=8)
    assert order == ["a", "b", "c"]


@pytest.mark.parametrize(
    ("nodes", "message"),
    [
        ([("a", ["b"]), ("b", ["a"])], "dependency cycle"),
        ([("a", ["a"])], "depends on itself"),
        ([("a", ["zzz"])], "unknown"),
        ([("a", []), ("a", [])], "duplicate"),
        ([], "no subtasks"),
        ([(str(i), []) for i in range(4)], "at most 3"),
    ],
)
def test_validate_dag_rejects_invalid_plans(nodes: list[Any], message: str) -> None:
    with pytest.raises(PlanError, match=message):
        validate_dag(nodes, max_nodes=3)


def test_validate_dag_accepts_known_external_dependencies() -> None:
    assert validate_dag([("x-a", ["plan"])], max_nodes=4, known=frozenset({"plan"})) == ["x-a"]
    with pytest.raises(PlanError, match="duplicate"):
        validate_dag([("plan", [])], max_nodes=4, known=frozenset({"plan"}))


def _tasks(**status: str) -> dict[str, dict[str, Any]]:
    deps = {"a": [], "b": [], "c": ["a", "b"], "d": ["c"]}
    return {k: {"status": v, "depends_on": deps[k]} for k, v in status.items()}


def test_ready_and_blocked_scheduling() -> None:
    order = ["a", "b", "c", "d"]
    tasks = _tasks(a="pending", b="pending", c="pending", d="pending")
    assert ready(tasks, order) == ["a", "b"]
    tasks = _tasks(a="done", b="running", c="pending", d="pending")
    assert ready(tasks, order) == []
    tasks = _tasks(a="done", b="done", c="pending", d="pending")
    assert ready(tasks, order) == ["c"]
    tasks = _tasks(a="done", b="failed", c="pending", d="pending")
    assert blocked_by_failure(tasks, order) == [("c", "b")]
    tasks["c"]["status"] = "skipped"
    assert blocked_by_failure(tasks, order) == [("d", "c")]  # transitive, one level per pass


# ------------------------------------------------------------------------------ workflows


def test_templates_of_fixed_workflows() -> None:
    research = template_plan("research", {})
    assert research is not None
    assert [(s.key, s.agent, s.depends_on) for s in research.subtasks] == [
        ("research", "research", []),
        ("knowledge", "knowledge", ["research"]),
    ]
    plan = template_plan("plan_execute", {})
    assert plan is not None
    assert plan.subtasks[0].inputs == {"expand": "execution"}
    page = str(uuid4())
    maintenance = template_plan("maintenance", {"page_id": page})
    assert maintenance is not None
    assert maintenance.subtasks[0].agent == "knowledge"
    assert maintenance.subtasks[0].inputs["page_id"] == page
    assert template_plan("complex", {}) is None
    with pytest.raises(PlanError, match="page_id"):
        template_plan("maintenance", {})
    with pytest.raises(PlanError, match="unknown workflow"):
        template_plan("swarm", {})


def test_expand_execution_maps_dependencies_and_bounds_size() -> None:
    plan = TaskPlan(
        objective="o",
        tasks=[
            {"key": "a", "title": "A", "tool": "search_workspace"},
            {"key": "b", "title": "B", "depends_on": ["a"]},
        ],
    )
    added = expand_execution(plan, parent_key="plan", existing=frozenset({"plan"}), max_total=8)
    assert [(s.key, s.agent, s.depends_on) for s in added] == [
        ("x-a", "execution", ["plan"]),
        ("x-b", "execution", ["plan", "x-a"]),
    ]
    assert added[0].inputs == {"task": "A", "tool_hint": "search_workspace"}
    with pytest.raises(PlanError, match="at most 2"):
        expand_execution(plan, parent_key="plan", existing=frozenset({"plan"}), max_total=2)


def test_task_plan_structural_checks() -> None:
    cyclic = TaskPlan(
        objective="o",
        tasks=[
            {"key": "a", "title": "A", "depends_on": ["b"]},
            {"key": "b", "title": "B", "depends_on": ["a"]},
        ],
    )
    with pytest.raises(PlanError, match="cycle"):
        check_task_plan(cyclic, max_tasks=8)
    dangling = TaskPlan(objective="o", tasks=[{"key": "a", "title": "A", "depends_on": ["z"]}])
    with pytest.raises(PlanError, match="unknown task"):
        check_task_plan(dangling, max_tasks=8)
    too_many = TaskPlan(objective="o", tasks=[{"key": f"t{i}", "title": "T"} for i in range(5)])
    with pytest.raises(PlanError, match="at most 4"):
        check_task_plan(too_many, max_tasks=4)


# ------------------------------------------------------------------------------ messages


def test_message_schemas_are_strict() -> None:
    with pytest.raises(ValidationError):
        Subtask(key="Bad Key", agent="research", title="x")
    with pytest.raises(ValidationError):
        Subtask(key="a", agent="supervisor", title="x")
    with pytest.raises(ValidationError):
        SupervisorPlan.model_validate({"subtasks": [], "extra": 1})
    with pytest.raises(ValidationError):
        Fact(statement="x", evidence_refs=["not-a-label"])
    with pytest.raises(ValidationError):
        AgentAction.model_validate({"action": "chat", "text": "hi"})
    with pytest.raises(ValidationError):
        VerificationReport(verdict="maybe", confidence=0.5)
    with pytest.raises(ValidationError):
        VerificationReport(verdict="pass", confidence=1.5)
    findings = ResearchFindings.model_validate(
        {"facts": [{"statement": "s", "evidence_refs": ["S1"], "status": "inferred"}]}
    )
    assert findings.facts[0].status == "inferred"
    assert KnowledgeReport().proposed_changesets == []
    assert ExecutionReport().steps == []


def test_agent_run_create_accepts_workflow_and_requires_page_for_maintenance() -> None:
    body = AgentRunCreate.model_validate({"request": "x", "workflow": "research"})
    assert body.workflow == "research"
    assert body.page_id is None
    assert AgentRunCreate.model_validate({"request": "x"}).workflow == "delegate"
    with pytest.raises(ValidationError, match="page_id"):
        AgentRunCreate.model_validate({"request": "x", "workflow": "maintenance"})
    with pytest.raises(ValidationError):
        AgentRunCreate.model_validate({"request": "x", "workflow": "swarm"})


# ------------------------------------------------------------------------------ permissions


class _In(ToolInput):
    pass


class _Out(ToolOutput):
    pass


async def _handler(ctx: Any, args: Any) -> _Out:
    return _Out()


def _spec(name: str, permission: PermissionClass = PermissionClass.READ) -> ToolSpec[Any, Any]:
    kw: dict[str, Any] = {}
    if permission in (PermissionClass.WRITE, PermissionClass.EXTERNAL_WRITE):
        kw = {"requires_approval": True, "min_role": Role.EDITOR}
    return ToolSpec(
        name=name,
        description=name,
        input_model=_In,
        output_model=_Out,
        permission=permission,
        handler=_handler,
        **kw,
    )


def test_permitted_tools_intersect_agent_list_with_role_tools() -> None:
    specs = {
        "search_workspace": _spec("search_workspace"),
        "get_page": _spec("get_page"),
        "append_to_page": _spec("append_to_page", PermissionClass.WRITE),
        "mcp:crm:find": _spec("mcp:crm:find", PermissionClass.EXTERNAL_READ),
        "mcp:crm:create": _spec("mcp:crm:create", PermissionClass.EXTERNAL_WRITE),
    }
    editor = list(specs)
    viewer = ["search_workspace", "get_page", "mcp:crm:find"]
    # graph tools are listed for research but absent from the registry: not offered
    assert permitted_tools("research", editor, specs) == [
        "search_workspace",
        "get_page",
        "mcp:crm:find",
    ]
    assert "append_to_page" in permitted_tools("knowledge", editor, specs)
    assert "append_to_page" not in permitted_tools("knowledge", viewer, specs)
    assert permitted_tools("planning", editor, specs) == ["search_workspace"]
    execution = permitted_tools("execution", editor, specs)
    assert "append_to_page" in execution
    assert "mcp:crm:find" in execution
    assert "mcp:crm:create" not in execution  # external writes are never automated
    assert "append_to_page" not in permitted_tools("execution", viewer, specs)
    with_graph = {**specs, "graph_search": _spec("graph_search")}
    assert "graph_search" in permitted_tools("research", [*editor, "graph_search"], with_graph)


def test_agent_specs_declare_budgets_and_outputs() -> None:
    for name in ("research", "knowledge", "planning", "execution"):
        spec = AGENT_SPECS[name]
        assert spec.output_model is not None
        assert 1 <= spec.max_tool_calls < spec.max_iterations
        assert spec.on_failure == "skip_dependents"
    assert AGENT_SPECS["supervisor"].tools == ()


# ------------------------------------------------------------------------------ state + routing


def test_usage_reducer_never_decreases_and_results_merge() -> None:
    assert _max_usage({"llm_calls": 3, "steps": 1}, {"llm_calls": 2, "steps": 4}) == {
        "llm_calls": 3,
        "steps": 4,
    }
    assert _merge({"a": {"x": 1}}, {"b": {"y": 2}}) == {"a": {"x": 1}, "b": {"y": 2}}


def test_route_after_dispatch_sends_running_subtasks_with_dependency_outputs() -> None:
    state: Any = {
        "run_id": "r",
        "user_id": "u",
        "workspace_id": "w",
        "tools": ["search_workspace"],
        "usage": {"llm_calls": 1},
        "order": ["a", "b", "c"],
        "subtasks": {
            "a": {"key": "a", "status": "done", "depends_on": []},
            "b": {"key": "b", "status": "running", "depends_on": ["a"]},
            "c": {"key": "c", "status": "running", "depends_on": []},
        },
        "outputs": {"a": {"facts": []}},
    }
    sends = SupervisorGraph.route_after_dispatch(state)
    assert isinstance(sends, list)
    assert [s.node for s in sends] == ["run_subtask", "run_subtask"]
    assert sends[0].arg["task"]["key"] == "b"
    assert sends[0].arg["dependencies"] == {"a": {"facts": []}}
    assert sends[1].arg["dependencies"] == {}
    assert sends[0].arg["run_id"] == "r"
    assert sends[0].arg["user_id"] == "u"
    for key in ("b", "c"):
        state["subtasks"][key]["status"] = "done"
    assert SupervisorGraph.route_after_dispatch(state) == "draft"


def test_after_verify_routes_revise_back_to_the_aggregator() -> None:
    assert SupervisorGraph.after_verify({"verification": {"verdict": "revise"}}) == "draft"
    assert SupervisorGraph.after_verify({"verification": {"verdict": "pass"}}) == (
        "approval_request"
    )
    assert SupervisorGraph.after_verify({"verification": {"verdict": "fail"}}) == (
        "approval_request"
    )


def test_remap_refs_translates_local_labels_and_reports_unknown() -> None:
    output = {"facts": [{"statement": "s", "evidence_refs": ["S1", "S2", "S9"]}], "n": 1}
    mapped, invalid = _remap_refs(output, {"S1": "S4", "S2": "S1"})
    assert mapped["facts"][0]["evidence_refs"] == ["S4", "S1"]
    assert invalid == ["S9"]


def test_plan_view_is_plan_step_compatible() -> None:
    subtasks = {
        "a": {"agent": "research", "title": "Read", "status": "cancelled"},
        "b": {"agent": "knowledge", "title": "Relate", "status": "done"},
    }
    view = _plan_view(subtasks, ["a", "b"])
    assert view == [
        {"index": 0, "title": "research: Read", "tool": None, "status": "skipped"},
        {"index": 1, "title": "knowledge: Relate", "tool": None, "status": "done"},
    ]


# ------------------------------------------------------------------------------ verification

EVIDENCE = [
    {"ref": "S1", "excerpt": "Reciprocal rank fusion merges lexical and semantic rankings."},
    {"ref": "S2", "excerpt": "The reranker reorders the top fifty candidates."},
]


def test_supported_draft_passes() -> None:
    outcome = verify_draft(
        "Reciprocal rank fusion merges lexical and semantic rankings [S1].",
        EVIDENCE,
        round_=0,
        max_rounds=1,
    )
    assert outcome.report.verdict == "pass"
    assert outcome.report.confidence == 1.0
    assert outcome.cited == ["S1"]
    assert outcome.feedback == []


def test_unsupported_claim_is_revised_then_failed_and_removed() -> None:
    draft = (
        "Reciprocal rank fusion merges lexical and semantic rankings [S1]. "
        "Revenue tripled to 900 million dollars in 2023 [S2]."
    )
    first = verify_draft(draft, EVIDENCE, round_=0, max_rounds=1)
    assert first.report.verdict == "revise"
    assert len(first.report.unsupported_claims) == 1
    assert any("not supported" in f for f in first.feedback)
    last = verify_draft(draft, EVIDENCE, round_=1, max_rounds=1)
    assert last.report.verdict == "fail"
    assert "Revenue" not in last.text
    assert "Reciprocal rank fusion" in last.text
    assert "could not confirm 1 statement" in last.text
    assert last.report.confidence == 0.5


def test_fabricated_citation_is_detected_and_removed() -> None:
    draft = "Reciprocal rank fusion merges lexical and semantic rankings [S1][S7]."
    outcome = verify_draft(draft, EVIDENCE, round_=1, max_rounds=1)
    assert outcome.report.verdict == "fail"
    assert "fabricated citation S7" in outcome.report.citation_problems
    assert "S7" not in outcome.text
    assert outcome.cited == ["S1"]


def test_unavailable_source_and_fact_problems_are_reported() -> None:
    draft = "Reciprocal rank fusion merges lexical and semantic rankings [S1]."
    outcome = verify_draft(
        draft,
        EVIDENCE,
        round_=0,
        max_rounds=0,
        unavailable_refs={"S1"},
        fact_problems=["unknown evidence label S5 in subtask research"],
    )
    assert outcome.report.verdict == "fail"
    assert "unavailable source S1" in outcome.report.citation_problems
    assert "unknown evidence label S5 in subtask research" in outcome.report.citation_problems
    assert outcome.cited == []


def test_no_evidence_caps_confidence_and_cited_labels_parse() -> None:
    outcome = verify_draft("No workspace evidence was found.", [], round_=0, max_rounds=1)
    assert outcome.report.verdict == "pass"
    assert outcome.report.confidence == 0.5
    assert cited_labels("a [S1, S2] b [S2] c [S10]") == ["S1", "S2", "S10"]
