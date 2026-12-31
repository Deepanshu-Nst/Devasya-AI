"""Test plugin for the real agent worker process (``AGENT_TEST_PLUGIN``, APP_ENV=test only).

Installs a DETERMINISTIC SCRIPTED LLM and three fake tools into the real ``AgentWorkerSettings``
worker so the crash-recovery test can SIGKILL a genuine worker mid-graph:

* ``mark_one`` / ``mark_three``: count their executions in Redis and return.
* ``gate``: records that it was entered, then blocks until the test opens a Redis flag.

Execution counters live in Redis (``devasya:test:agent:{run_id}:calls:{tool}``) because the
process is killed and restarted.
"""

# ruff: noqa: ASYNC110
from __future__ import annotations

import asyncio
import os
from typing import Any
from uuid import UUID

from devasya_api.tools.registry import (
    PermissionClass,
    ToolContext,
    ToolInput,
    ToolOutput,
    ToolRegistry,
    ToolSpec,
)
from tests.integration.agent_support import ScriptedLLM


class Nothing(ToolInput):
    pass


class Results(ToolOutput):
    results: list[dict[str, Any]]


def key(run_id: UUID | None, suffix: str) -> str:
    return f"devasya:test:agent:{run_id}:{suffix}"


async def _count(ctx: ToolContext, tool: str) -> None:
    await ctx.service("redis").incr(key(ctx.run_id, f"calls:{tool}"))


async def _result(ctx: ToolContext) -> Results:
    page_id = os.environ["AGENT_TEST_PAGE_ID"]
    return Results(
        results=[
            {
                "page_id": page_id,
                "page_title": "Roadmap",
                "excerpt": "Reciprocal rank fusion merges rankings.",
                "route": f"/p/{page_id}",
            }
        ]
    )


async def mark_one(ctx: ToolContext, args: Nothing) -> Results:
    await _count(ctx, "mark_one")
    return await _result(ctx)


async def mark_three(ctx: ToolContext, args: Nothing) -> Results:
    await _count(ctx, "mark_three")
    return await _result(ctx)


async def gate(ctx: ToolContext, args: Nothing) -> Results:
    redis = ctx.service("redis")
    if str(ctx.run_id) != os.environ.get("AGENT_TEST_GATE_RUN"):
        return await _result(ctx)  # the sweeper may hand this worker unrelated leftover runs
    await _count(ctx, "gate")
    await redis.set(key(ctx.run_id, "entered"), "1", ex=600)
    while not await redis.exists(key(ctx.run_id, "open")):
        await asyncio.sleep(0.2)
    return await _result(ctx)


def install(ctx: dict[str, Any]) -> None:
    registry = ToolRegistry()
    for name, handler in (("mark_one", mark_one), ("gate", gate), ("mark_three", mark_three)):
        registry.register(
            ToolSpec(
                name=name,
                description=f"Test double {name}.",
                input_model=Nothing,
                output_model=Results,
                permission=PermissionClass.READ,
                handler=handler,
                timeout_seconds=300,
            )
        )
    ctx["agent_registry"] = registry.freeze()
    ctx["agent_tool_services"] = {"redis": ctx["redis"]}
    ctx["agent_llm_provider"] = ScriptedLLM(
        plan=[
            {"title": "Step one", "tool": "mark_one"},
            {"title": "Wait at the gate", "tool": "gate"},
            {"title": "Step three", "tool": "mark_three"},
        ],
        args={"mark_one": {}, "gate": {}, "mark_three": {}},
    )
