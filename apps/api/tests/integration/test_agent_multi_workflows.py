"""M6 supervisor workflows end to end: research, plan_execute, maintenance, complex.

Scripted LLM and fake read tools (``multi_agent_support``); registry, write tools, RLS,
lease SQL and LangGraph checkpoints are real. Orchestration mechanics, not model quality.
"""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
from uuid import UUID

import pytest

from tests.integration.multi_agent_support import (
    EXCERPT,
    MultiEnv,
    build_multi_registry,
    finish,
    multi_env,  # noqa: F401
    research_script,
    settings,  # noqa: F401 - fixture override (LLM model configured)
    tool,
)

pytestmark = pytest.mark.integration


async def test_research_workflow_runs_agents_in_order_and_cites(multi_env: MultiEnv) -> None:
    env = multi_env
    research_script(env.llm)
    run_id = await env.start("research")

    assert await env.execute(run_id) == "completed"

    row = await env.row(run_id)
    assert row["workflow"] == "research"
    assert row["lease_owner"] is None
    subtasks = await env.subtasks(run_id)
    assert list(subtasks) == ["research", "knowledge", "verification"]
    assert [s["status"] for s in subtasks.values()] == ["done", "done", "done"]
    assert subtasks["knowledge"]["depends_on"] == ["research"]
    # knowledge started only after research completed (dependency order)
    assert subtasks["knowledge"]["started_at"] >= subtasks["research"]["completed_at"]
    facts = subtasks["research"]["output"]["facts"]
    assert facts[0]["evidence_refs"] == ["S1"]
    assert subtasks["verification"]["output"]["verdict"] == "pass"

    types = await env.types(run_id)
    for expected in (
        "supervisor.plan",
        "route",
        "subtask.started",
        "subtask.completed",
        "verification.completed",
        "summary",
    ):
        assert expected in types
    assert types.index("supervisor.plan") < types.index("subtask.started")
    assert types.index("verification.completed") < types.index("summary")
    plan_event = (await env.of_type(run_id, "supervisor.plan"))[0]
    assert plan_event["source"] == "template"
    assert [s["agent"] for s in plan_event["subtasks"]] == ["research", "knowledge"]
    verification = (await env.of_type(run_id, "verification.completed"))[0]
    assert verification["verdict"] == "pass"
    tool_events = await env.of_type(run_id, "tool.completed")
    assert next((e["tool"], e["subtask"]) for e in tool_events) == ("search_workspace", "research")

    result = row["result"]
    assert [c["ref"] for c in result["citations"]] == ["S1"]
    assert result["citations"][0]["excerpt"] == EXCERPT
    assert "[S1]" in result["answer"]
    assert row["summary"].startswith(result["answer"])
    assert "Verification: pass" in row["summary"]
    # agents exchanged typed outputs only: the knowledge agent saw research's output as data
    knowledge_prompt = next(m for p, m in env.llm.calls if p == "agent:knowledge")
    assert '<untrusted_data source="subtask:research">' in knowledge_prompt[-1].content
    # PlanStep view of the subtasks for the existing run list
    assert [p["status"] for p in row["plan"]] == ["done", "done"]


async def test_plan_execute_expands_plan_and_runs_execution_by_dependency(
    multi_env: MultiEnv,
) -> None:
    env = multi_env
    env.llm.actions = {
        "plan": [
            finish(
                {
                    "objective": "Write a status note",
                    "tasks": [
                        {"key": "find", "title": "Find the roadmap", "tool": "search_workspace"},
                        {"key": "note", "title": "Append a note", "depends_on": ["find"]},
                    ],
                    "blockers": [],
                    "missing_info": ["The due date"],
                }
            )
        ],
        "x-find": [tool("search_workspace", query="roadmap"), finish({"summary": "found"})],
        "x-note": [
            tool("append_to_page", page_id="@PAGE@", content_markdown="Status: on track"),
            finish({"summary": "proposed a note"}),
        ],
    }
    run_id = await env.start("plan_execute", actor=env.world.editor, request="Add a status note")

    assert await env.execute(run_id) == "waiting_approval"

    subtasks = await env.subtasks(run_id)
    assert list(subtasks) == ["plan", "x-find", "x-note", "verification"]
    assert subtasks["x-note"]["depends_on"] == ["plan", "x-find"]
    assert subtasks["x-note"]["started_at"] >= subtasks["x-find"]["completed_at"]
    assert subtasks["x-find"]["started_at"] >= subtasks["plan"]["completed_at"]
    note = subtasks["x-note"]["output"]
    assert note["steps"][0]["tool"] == "append_to_page"
    assert len(note["changeset_ids"]) == 1
    plans = await env.of_type(run_id, "supervisor.plan")
    assert [p["revision"] for p in plans] == [1, 2]
    assert [s["key"] for s in plans[1]["subtasks"]] == ["x-find", "x-note"]
    assert "approval.waiting" in await env.types(run_id)
    row = await env.row(run_id)
    assert row["status"] == "waiting_approval"


async def test_maintenance_reads_page_uses_graph_when_present_and_proposes(
    multi_env: MultiEnv,
) -> None:
    env = multi_env
    env.runtime = env.runtime_with(build_multi_registry(env.tools, with_graph=True))
    env.tools.page_text = "Decision: RRF is the default ranking."
    env.llm.actions = {
        "maintain": [
            tool("get_page", page_id="@PAGE@"),
            tool("graph_search", query="RRF", depth=1),
            tool("append_to_page", page_id="@PAGE@", content_markdown="Related: hybrid search"),
            finish(
                {
                    "related_pages": [{"page_id": "@OTHER@", "title": "A other"}],
                    "duplicates": [],
                    "conflicts": [],
                    "proposed_updates": [{"page_id": "@PAGE@", "summary": "Link hybrid search"}],
                }
            ),
        ]
    }
    run_id = await env.start(
        "maintenance",
        actor=env.world.editor,
        request="Process the new content",
        page_id=UUID(env.page),
    )
    assert (await env.row(run_id))["context"] == {"page_id": env.page}

    assert await env.execute(run_id) == "waiting_approval"

    assert [c[0] for c in env.tools.calls][:2] == ["get_page", "graph_search"]
    subtasks = await env.subtasks(run_id)
    out = subtasks["maintain"]["output"]
    assert subtasks["maintain"]["input"]["page_id"] == env.page
    assert len(out["proposed_changesets"]) == 1
    assert out["related_pages"][0]["page_id"] == str(env.world.other_a["id"])
    # graph results are citable evidence (search_workspace shape)
    assert "RRF combines" in env.llm.prompt_text


async def test_maintenance_works_without_graph_tools(multi_env: MultiEnv) -> None:
    env = multi_env
    env.llm.actions = {
        "maintain": [
            tool("graph_search", query="RRF"),  # not registered: denied, not invoked
            finish({"related_pages": []}),
        ]
    }
    run_id = await env.start(
        "maintenance", actor=env.world.editor, request="Process", page_id=UUID(env.page)
    )
    assert await env.execute(run_id) == "completed"
    agent_prompt = next(m for p, m in env.llm.calls if p == "agent:maintain")
    assert "graph_search" not in agent_prompt[0].content  # never offered
    assert env.tools.calls == []
    assert (await env.subtasks(run_id))["maintain"]["status"] == "done"


async def test_complex_supervisor_decomposes_and_runs_independent_subtasks_in_parallel(
    multi_env: MultiEnv,
) -> None:
    env = multi_env
    env.llm.supervisor = {
        "subtasks": [
            {"key": "a", "agent": "research", "title": "Look at ranking"},
            {"key": "b", "agent": "research", "title": "Look at indexing"},
            {"key": "c", "agent": "knowledge", "title": "Relate", "depends_on": ["a", "b"]},
        ],
        "rationale": "two independent reads, then relate",
    }
    env.llm.actions = {
        "a": [tool("search_workspace", query="ranking"), finish({"facts": []})],
        "b": [tool("search_workspace", query="indexing"), finish({"facts": []})],
        "c": [finish({})],
    }
    env.tools.search_mode = "barrier"
    run_id = await env.start("complex", request="Compare ranking and indexing")

    assert await env.execute(run_id) == "completed"

    assert env.tools.max_concurrent == 2  # both branches were inside the tool at once
    subtasks = await env.subtasks(run_id)
    assert [subtasks[k]["status"] for k in "abc"] == ["done", "done", "done"]
    assert subtasks["c"]["started_at"] >= max(
        subtasks["a"]["completed_at"], subtasks["b"]["completed_at"]
    )
    plan = (await env.of_type(run_id, "supervisor.plan"))[0]
    assert plan["source"] == "llm"
    routes = await env.of_type(run_id, "route")
    assert {r["to"] for r in routes if r["from"] == "supervisor"} == {"research", "knowledge"}
    assert env.llm.count("supervisor") == 1


async def test_complex_parallelism_is_bounded(multi_env: MultiEnv) -> None:
    env = multi_env
    env.settings = env.settings.model_copy(update={"multi_agent_max_parallel": 1})
    env.runtime.settings = env.settings
    env.tools.barrier_target, env.tools.barrier_timeout = 2, 0.3
    env.llm.supervisor = {
        "subtasks": [
            {"key": "a", "agent": "research", "title": "One"},
            {"key": "b", "agent": "research", "title": "Two"},
        ]
    }
    env.llm.actions = {
        "a": [tool("search_workspace", query="1"), finish()],
        "b": [tool("search_workspace", query="2"), finish()],
    }
    env.tools.search_mode = "barrier"
    run_id = await env.start("complex")
    assert await env.execute(run_id) == "completed"
    assert env.tools.max_concurrent == 1


async def test_complex_invalid_plan_is_repaired_once_then_fails(multi_env: MultiEnv) -> None:
    env = multi_env
    cyclic = {
        "subtasks": [
            {"key": "a", "agent": "research", "title": "A", "depends_on": ["b"]},
            {"key": "b", "agent": "research", "title": "B", "depends_on": ["a"]},
        ]
    }
    env.llm.supervisor = cyclic
    run_id = await env.start("complex")
    assert await env.execute(run_id) == "failed"
    row = await env.row(run_id)
    assert row["error_code"] == "llm_invalid_output"
    assert env.llm.count("supervisor") == 2  # one repair attempt
    repair = env.llm.calls[-1][1][-1].content
    assert "dependency cycle" in repair
    assert await env.subtasks(run_id) == {}


async def test_failed_subtask_is_retried_once_then_dependents_are_skipped(
    multi_env: MultiEnv,
) -> None:
    from devasya_api.llm.errors import LLMUnavailableError

    env = multi_env
    env.llm.supervisor = {
        "subtasks": [
            {"key": "a", "agent": "research", "title": "Works"},
            {"key": "b", "agent": "research", "title": "Breaks"},
            {"key": "c", "agent": "knowledge", "title": "Needs b", "depends_on": ["b"]},
        ]
    }
    env.llm.actions = {"a": [tool("search_workspace", query="x"), finish()]}
    # every LLM call of b fails (provider retries included): two subtask attempts
    env.llm.errors["b"] = [LLMUnavailableError() for _ in range(20)]
    run_id = await env.start("complex")
    assert await env.execute(run_id) == "completed"
    subtasks = await env.subtasks(run_id)
    assert subtasks["a"]["status"] == "done"
    assert subtasks["b"]["status"] == "failed"
    assert subtasks["b"]["attempts"] == 2
    assert subtasks["b"]["error_code"] == "llm_unavailable"
    assert subtasks["c"]["status"] == "skipped"
    assert subtasks["c"]["error_code"] == "dependency_failed"
    completed = await env.of_type(run_id, "subtask.completed")
    assert {
        "key": "c",
        "agent": "knowledge",
        "status": "skipped",
        "outcome": "dependency_failed",
    } in (completed)
    summary = (await env.row(run_id))["summary"]
    assert "1 done, 1 failed, 1 skipped" in summary


async def test_injected_tool_failure_is_retried_by_the_runtime(multi_env: MultiEnv) -> None:
    env = multi_env
    research_script(env.llm)
    env.tools.fail_next["search_workspace"] = 1
    run_id = await env.start("research")
    assert await env.execute(run_id) == "completed"
    assert env.tools.count("search_workspace") == 2
    assert env.sleeps  # backoff was applied
    completed = await env.of_type(run_id, "tool.completed")
    assert [e["ok"] for e in completed if e["tool"] == "search_workspace"] == [False, True]
    assert len(set(env.tools.keys)) == 1  # the retry reused the idempotency key


async def test_subtask_timeout_fails_the_subtask_not_the_run(multi_env: MultiEnv) -> None:
    env = multi_env
    env.settings = env.settings.model_copy(update={"multi_agent_subtask_timeout_seconds": 0.3})
    env.runtime.settings = env.settings
    env.llm.supervisor = {
        "subtasks": [
            {"key": "slow", "agent": "research", "title": "Slow"},
            {"key": "fast", "agent": "research", "title": "Fast"},
        ]
    }
    env.llm.actions = {
        "slow": [tool("search_workspace", query="slow"), finish()],
        "fast": [finish()],
    }
    env.tools.search_mode, env.tools.gate_queries = "gate", {"slow"}
    run_id = await env.start("complex")
    assert await asyncio.wait_for(env.execute(run_id), 30) == "completed"
    subtasks = await env.subtasks(run_id)
    assert subtasks["slow"]["status"] == "failed"
    assert subtasks["slow"]["error_code"] == "subtask_timeout"
    assert subtasks["slow"]["attempts"] == 2
    assert subtasks["fast"]["status"] == "done"
