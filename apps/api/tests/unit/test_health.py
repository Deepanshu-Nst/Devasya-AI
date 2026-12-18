from __future__ import annotations

import asyncio
from collections.abc import Sequence

from fastapi import FastAPI
from httpx import AsyncClient

from devasya_api.api.dependencies import get_health_checks
from devasya_api.services.health import CheckFailedError, DependencyCheck, run_readiness


class FakeCheck:
    def __init__(self, name: str, error: Exception | None = None, delay: float = 0) -> None:
        self.name = name
        self._error = error
        self._delay = delay

    async def check(self) -> None:
        await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error


def _override(app: FastAPI, checks: Sequence[DependencyCheck]) -> None:
    app.dependency_overrides[get_health_checks] = lambda: checks


async def test_live(client: AsyncClient) -> None:
    r = await client.get("/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_v1_health_shape(client: AsyncClient) -> None:
    r = await client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {
        "status": "ok",
        "service": "devasya-api",
        "version": "0.1.0",
        "environment": "test",
    }


async def test_ready_ok(app: FastAPI, client: AsyncClient) -> None:
    _override(app, [FakeCheck("postgres"), FakeCheck("redis")])
    r = await client.get("/health/ready")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert [c["name"] for c in body["checks"]] == ["postgres", "redis"]
    assert all(c["status"] == "ok" and "latency_ms" in c for c in body["checks"])


async def test_ready_failure_hides_details(app: FastAPI, client: AsyncClient) -> None:
    leaky = RuntimeError("could not connect postgresql://user:hunter2@db/x")
    _override(app, [FakeCheck("postgres", leaky), FakeCheck("redis")])
    r = await client.get("/health/ready")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "error"
    failed = body["checks"][0]
    assert failed == {
        "name": "postgres",
        "status": "error",
        "latency_ms": failed["latency_ms"],
        "error_code": "unavailable",
    }
    assert "hunter2" not in r.text


async def test_check_specific_error_code_and_timeout() -> None:
    report = await run_readiness(
        [FakeCheck("pgvector", CheckFailedError("extension_missing")), FakeCheck("slow", delay=1)],
        timeout_seconds=0.05,
    )
    codes = {c.name: c.error_code for c in report.checks}
    assert codes == {"pgvector": "extension_missing", "slow": "timeout"}
    assert report.status == "error"
