"""Spans from a real request and from the outbox relay and job (needs Postgres and Redis)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import text

from devasya_api.core import telemetry
from devasya_api.core.config import Settings
from devasya_api.main import create_app
from devasya_api.workers.jobs import process_outbox_event

from ..integration.test_outbox_support import Harness, harness  # noqa: F401

pytestmark = pytest.mark.integration

TOKEN = "super-secret-bearer-value"  # noqa: S105


@pytest.fixture
def exporter() -> Iterator[InMemorySpanExporter]:
    telemetry.reset_telemetry_for_tests()
    exp = InMemorySpanExporter()
    telemetry.init_telemetry(Settings(_env_file=None), span_processors=[SimpleSpanProcessor(exp)])
    yield exp
    telemetry.reset_telemetry_for_tests()


@pytest.fixture
async def client(exporter: InMemorySpanExporter) -> AsyncIterator[AsyncClient]:
    app: FastAPI = create_app(Settings(_env_file=None))

    @app.get("/_probe")
    async def probe(request: Request) -> dict[str, int]:
        async with request.app.state.session_factory() as session:
            value = (await session.execute(text("SELECT 41 + :n"), {"n": 1})).scalar_one()
        return {"value": value}

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c,
    ):
        yield c


def _attributes(spans: tuple[ReadableSpan, ...]) -> list[tuple[str, Any]]:
    return [(k, v) for s in spans for k, v in (s.attributes or {}).items()]


async def test_request_produces_http_and_sqlalchemy_spans_without_secrets(
    client: AsyncClient, exporter: InMemorySpanExporter
) -> None:
    response = await client.get(
        "/_probe", headers={"Authorization": f"Bearer {TOKEN}", "X-Request-ID": "probe-1"}
    )
    assert response.status_code == 200
    spans = exporter.get_finished_spans()
    assert any(s.kind.name == "SERVER" and "/_probe" in s.name for s in spans)
    db_spans = [s for s in spans if (s.attributes or {}).get("db.system") == "postgresql"]
    assert db_spans
    attrs = _attributes(spans)
    assert not any("authorization" in k.lower() or "cookie" in k.lower() for k, _ in attrs)
    assert not any(TOKEN in str(v) for _, v in attrs)
    # Statement text is recorded with placeholders; bound parameter values are not.
    statements = " ".join(str((s.attributes or {}).get("db.statement", "")) for s in db_spans)
    assert "SELECT 41 + $1" in statements  # placeholder only; the bound value is not recorded
    assert not any(k.startswith("db.statement.param") for k, _ in attrs)
    assert any(v == "probe-1" for k, v in attrs if k == "devasya.request_id")
    # One trace id is shared by the HTTP span and its database spans.
    server = next(s for s in spans if s.kind.name == "SERVER")
    assert {s.context.trace_id for s in db_spans} == {server.context.trace_id}


async def test_token_like_query_parameters_are_scrubbed_from_server_spans(
    client: AsyncClient, exporter: InMemorySpanExporter
) -> None:
    canary = "query-canary-value-9b1c"
    response = await client.get(f"/_probe?access_token={canary}&page=2")
    assert response.status_code == 200
    attrs = _attributes(exporter.get_finished_spans())
    assert not any(canary in str(v) for _, v in attrs)
    # Non-sensitive parameters are kept for debugging.
    assert any("page=2" in str(v) for _, v in attrs), sorted({k for k, _ in attrs})


async def test_relay_and_handler_spans(harness: Harness, exporter: InMemorySpanExporter) -> None:  # noqa: F811
    event_id = await harness.insert_event()
    assert await harness.relay().poll_once() == 1
    assert await process_outbox_event(harness.job_ctx(), str(event_id)) == "processed"
    names = {s.name for s in exporter.get_finished_spans()}
    assert {"outbox.relay.poll", "outbox.handle"} <= names
    handle = next(s for s in exporter.get_finished_spans() if s.name == "outbox.handle")
    assert handle.attributes is not None
    assert handle.attributes["outbox.outcome"] == "processed"
