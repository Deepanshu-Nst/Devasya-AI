"""GraphRAG in Ask (fake LLM on app.state) and the graph tools through the registry."""

# ruff: noqa: F811

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from devasya_api.agents.evidence import extract_evidence
from devasya_api.agents.tooling import build_registry_and_services
from devasya_api.ask.prompt import SYSTEM_PROMPT
from devasya_api.graph.ask import GRAPH_NOTICE
from devasya_api.mcp.server import build_default_registry
from devasya_api.tools.graph import build_graph_tools
from devasya_api.tools.registry import ToolContext, ToolRegistry
from tests.integration.ask_support import FakeLLM, parse_sse
from tests.integration.conftest import Actor, Api
from tests.integration.graph_support import GRAPH_PAGES, build_graph, node
from tests.integration.knowledge_support import KnowledgeEnv, Tenant, kenv  # noqa: F401

pytestmark = pytest.mark.integration

QUESTION = "Which decisions came out of the meeting Ines Duarte attended?"


@pytest.fixture
async def graph_ask(kenv: KnowledgeEnv, make_actor: Any, app: FastAPI) -> tuple[Tenant, FakeLLM]:
    tenant = await kenv.tenant(make_actor("Alice"), GRAPH_PAGES)
    await build_graph(kenv, tenant)
    app.state.settings = kenv.settings.model_copy(
        update={
            "ask_rate_limit_per_minute": 1000,
            "llm_model": "fake-model",
            # This contract checks the grounded prompt; hybrid has its own tests.
            "ask_answer_mode": "grounded",
        }
    )
    llm = FakeLLM()
    app.state.llm_provider = llm
    return tenant, llm


async def _ask(api: Api, actor: Actor, ws: UUID, stream: bool = False, **body: Any) -> Any:
    headers = dict(actor.headers)
    if stream:
        headers["Accept"] = "text/event-stream"
    return await api.client.post(
        f"/api/v1/workspaces/{ws}/ask", headers=headers, json={"question": QUESTION, **body}
    )


async def test_ask_with_graph_adds_context_labelled_facts_and_explanations(
    graph_ask: tuple[Tenant, FakeLLM], api: Api
) -> None:
    tenant, llm = graph_ask
    r = await _ask(api, tenant.owner, tenant.workspace_id, use_graph=True)
    assert r.status_code == 200, r.text
    body = r.json()
    graph = body["graph"]
    assert graph["used"] is True
    assert "Ines Duarte" in {e["name"] for e in graph["entities"]}
    assert graph["facts"]
    assert {f["status"] for f in graph["facts"]} <= {"inferred", "confirmed"}
    channels = [set(e["channels"]) for e in graph["explanations"]]
    assert any("graph" in c for c in channels)
    graph_only = [e for e in graph["explanations"] if e["channels"] == ["graph"]]
    assert all(e["graph_path"] for e in graph_only)
    assert body["assistant_message"]["metadata"]["graph"]["used"] is True

    [call] = llm.calls
    system, user = call[0].content, call[-1].content
    assert system == SYSTEM_PROMPT  # constant system prompt
    assert GRAPH_NOTICE in user
    assert "<graph_facts>" in user
    assert "[inferred " in user
    assert user.index("<graph_facts>") < user.index("<question>")
    assert user.index("</evidence>") < user.index("<graph_facts>")
    # Citations still point at evidence blocks only.
    citations = body["assistant_message"]["citations"]
    assert citations
    assert all(c["block_id"] and c["page_id"] for c in citations)


async def test_ask_without_graph_is_unchanged(graph_ask: tuple[Tenant, FakeLLM], api: Api) -> None:
    tenant, llm = graph_ask
    r = await _ask(api, tenant.owner, tenant.workspace_id, use_graph=False)
    assert r.status_code == 200, r.text
    assert r.json()["graph"] is None
    assert "graph" not in r.json()["assistant_message"]["metadata"]
    assert "<graph_facts>" not in llm.calls[-1][-1].content


async def test_sse_sends_graph_event_before_tokens(
    graph_ask: tuple[Tenant, FakeLLM], api: Api
) -> None:
    tenant, _ = graph_ask
    r = await _ask(api, tenant.owner, tenant.workspace_id, stream=True, use_graph=True)
    assert r.status_code == 200
    events = parse_sse(r.text)
    names = [n for n, _ in events]
    assert names.index("retrieval") < names.index("graph") < names.index("delta")
    data = dict(events)["graph"]
    assert data["used"] is True
    assert data["facts"]


async def test_graph_tools_via_registry_yield_citable_evidence(
    kenv: KnowledgeEnv, make_actor: Any, app_engine: AsyncEngine
) -> None:
    tenant = await kenv.tenant(make_actor("Alice"), GRAPH_PAGES)
    await build_graph(kenv, tenant)
    registry = ToolRegistry()
    for spec in build_graph_tools():
        registry.register(spec)
    registry.freeze()
    factory = async_sessionmaker(app_engine, expire_on_commit=False)

    def ctx(user_id: UUID) -> ToolContext:
        return ToolContext(
            user_id=user_id,
            workspace_id=tenant.workspace_id,
            origin="agent",
            session_factory=factory,
            settings=kenv.settings,
        )

    result = await registry.invoke(ctx(tenant.owner.user_id), "graph_search", {"query": QUESTION})
    assert result.ok, result
    output = result.output
    assert output is not None
    assert output["results"]
    assert output["facts"]
    evidence = extract_evidence(output, [])
    assert evidence
    assert all(e["page_id"] and e["block_id"] and e["excerpt"] for e in evidence)
    assert [e["ref"] for e in evidence] == [f"S{i}" for i in range(1, len(evidence) + 1)]

    nordcell = await node(kenv, tenant, "Nordcell")
    neighbours = await registry.invoke(
        ctx(tenant.owner.user_id), "graph_neighbors", {"node_id": str(nordcell["id"])}
    )
    assert neighbours.ok
    assert neighbours.output is not None
    assert "VoltCore" in {n["name"] for n in neighbours.output["nodes"]}

    stranger = make_actor("Mallory")
    await kenv.api.bootstrap(stranger)
    denied = await registry.invoke(ctx(stranger.user_id), "graph_search", {"query": "Nordcell"})
    assert not denied.ok
    assert denied.error_code == "not_found"


def test_graph_tools_are_registered_for_agents_and_mcp(kenv: KnowledgeEnv) -> None:
    registry, _ = build_registry_and_services(settings=kenv.settings)
    assert {"graph_search", "graph_neighbors"} <= set(registry.names())
    assert {"graph_search", "graph_neighbors"} <= set(build_default_registry().names())
