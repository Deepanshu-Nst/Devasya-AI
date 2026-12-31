"""Spans and logs of an agent run carry ids, counts and codes only."""

# ruff: noqa: F811
from __future__ import annotations

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from devasya_api.agents import telemetry
from tests.integration.agent_support import (
    SEARCH_THEN_PROPOSE,
    AgentEnv,
    agent_env,  # noqa: F401
    script_for,
    settings,  # noqa: F401
)

pytestmark = pytest.mark.integration

REQUEST = "Quarterly secret-codename Bluebird roadmap summary"


async def test_spans_cover_run_nodes_tools_and_approval_without_content(
    agent_env: AgentEnv, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(telemetry, "tracer", provider.get_tracer("test"))
    env = agent_env
    env.llm.plan = SEARCH_THEN_PROPOSE
    env.llm.args = script_for(env.world)
    run_id = await env.start(actor=env.world.editor, request=REQUEST)
    assert await env.execute(run_id) == "waiting_approval"
    await env.set_changesets(run_id, "applied", actor=env.world.editor)
    assert await env.execute(run_id) == "completed"

    spans = exporter.get_finished_spans()
    names = [s.name for s in spans]
    assert names.count("agent.run") == 2  # one per attempt (initial + resume)
    for node in ("resolve_scope", "plan", "select_tool", "execute", "validate", "summarize"):
        assert f"agent.node.{node}" in names
    assert names.count("agent.tool") == 2
    assert "agent.approval.wait" in names
    run_span = next(s for s in spans if s.name == "agent.run")
    attrs = dict(run_span.attributes or {})
    assert attrs["agent.run_id"] == str(run_id)
    assert attrs["agent.outcome"] == "waiting_approval"
    assert "agent.usage.llm_calls" in attrs
    blob = " ".join(str(v) for s in spans for v in (s.attributes or {}).values()).lower()
    blob += " ".join(str(s.events) for s in spans).lower()
    for secret in ("bluebird", "reciprocal rank", "ignore previous", "scripted-model"):
        assert secret not in blob
    logs = caplog.text.lower()
    assert "bluebird" not in logs
    assert "reciprocal rank" not in logs
    events = " ".join(str(p) for _, _, p in await env.events(run_id)).lower()
    assert "bluebird" not in events  # progress events never echo the request
