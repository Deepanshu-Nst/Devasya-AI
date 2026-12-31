"""Evaluation dashboard: gating (404), listing, reading and path traversal."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from devasya_api.auth.dependencies import build_auth_verifier
from devasya_api.core.config import Settings
from devasya_api.main import create_app
from tests.unit.evaluation_support import write_report
from tests.unit.jwt_support import JwksServer, claims_for, make_ec_key, sign

KEY = make_ec_key()
ALLOWED = uuid4()
OTHER = uuid4()
RUN_OLD = "retrieval-20260701T000000Z-abc1234"
RUN_NEW = "retrieval-20260702T000000Z-abc1234"


def headers(user: UUID) -> dict[str, str]:
    return {"Authorization": f"Bearer {sign(KEY, claims_for(user))}"}


async def make_client(
    tmp_path: Path, *, enabled: bool = True, users: list[UUID] | None = None
) -> tuple[AsyncClient, FastAPI]:
    settings = Settings(
        _env_file=None,
        app_env="test",
        supabase_url="https://auth.devasya.test",
        eval_dashboard_enabled=enabled,
        eval_dashboard_user_ids=[ALLOWED] if users is None else users,
        eval_reports_dir=tmp_path,
    )
    app = create_app(settings)
    app.state.auth_verifier = build_auth_verifier(settings, fetcher=JwksServer([KEY]))
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test"), app


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    write_report(tmp_path, RUN_OLD, day=1)
    write_report(tmp_path, RUN_NEW, day=2)
    (tmp_path / "not-a-report").mkdir()
    (tmp_path / "broken-run").mkdir()
    (tmp_path / "broken-run" / "report.json").write_text("{not json")
    c, _ = await make_client(tmp_path)
    async with c:
        yield c


async def test_allowed_user_lists_reports_newest_first(client: AsyncClient) -> None:
    r = await client.get("/api/v1/evaluation/reports", headers=headers(ALLOWED))
    assert r.status_code == 200
    reports = r.json()["reports"]
    assert [item["run_id"] for item in reports] == [RUN_NEW, RUN_OLD]
    first = reports[0]
    assert first["dataset"] == "workspace-eval"
    assert first["dataset_version"] == "1.0.0"
    assert first["summary"]["best_mode"] == "hybrid"


async def test_allowed_user_reads_report(client: AsyncClient) -> None:
    r = await client.get(f"/api/v1/evaluation/reports/{RUN_OLD}", headers=headers(ALLOWED))
    assert r.status_code == 200
    body = r.json()
    assert body["run_id"] == RUN_OLD
    assert body["modes"][0]["name"] == "hybrid"


async def test_unlisted_user_gets_404(client: AsyncClient) -> None:
    for path in ("/reports", f"/reports/{RUN_OLD}"):
        r = await client.get(f"/api/v1/evaluation{path}", headers=headers(OTHER))
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"


async def test_anonymous_gets_401(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/evaluation/reports")).status_code == 401


async def test_disabled_dashboard_is_404_even_for_listed_user(tmp_path: Path) -> None:
    write_report(tmp_path, RUN_OLD)
    c, _ = await make_client(tmp_path, enabled=False)
    async with c:
        for path in ("/reports", f"/reports/{RUN_OLD}"):
            r = await c.get(f"/api/v1/evaluation{path}", headers=headers(ALLOWED))
            assert r.status_code == 404


async def test_empty_allow_list_is_404(tmp_path: Path) -> None:
    c, _ = await make_client(tmp_path, users=[])
    async with c:
        r = await c.get("/api/v1/evaluation/reports", headers=headers(ALLOWED))
        assert r.status_code == 404


@pytest.mark.parametrize(
    "run_id",
    [
        "..",
        "%2e%2e",
        "..%2fsecret",
        "a%2fb",
        "%2e%2e%2f%2e%2e%2fetc%2fpasswd",
        "a.b",
        "-x",
        "x" * 101,
        "missing-run",
        "not-a-report",
        "broken-run",
    ],
)
async def test_traversal_and_unknown_ids_are_404(client: AsyncClient, run_id: str) -> None:
    r = await client.get(f"/api/v1/evaluation/reports/{run_id}", headers=headers(ALLOWED))
    assert r.status_code == 404


async def test_symlink_escaping_the_directory_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    reports = tmp_path / "reports"
    write_report(outside, RUN_OLD)
    reports.mkdir()
    (reports / "linked-run").symlink_to(outside / RUN_OLD)
    c, _ = await make_client(reports)
    async with c:
        r = await c.get("/api/v1/evaluation/reports/linked-run", headers=headers(ALLOWED))
        assert r.status_code == 404


async def test_missing_reports_directory_lists_nothing(tmp_path: Path) -> None:
    c, _ = await make_client(tmp_path / "does-not-exist")
    async with c:
        r = await c.get("/api/v1/evaluation/reports", headers=headers(ALLOWED))
        assert r.status_code == 200
        assert r.json() == {"reports": []}


async def test_answer_reports_are_listed_and_served(tmp_path: Path) -> None:
    run_id = "answers-mock-20260702T000000Z-abc1234"
    folder = tmp_path / run_id
    folder.mkdir()
    (folder / "report.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "kind": "answers",
                "created_at": "2026-07-02T00:00:00Z",
                "title": "Answer quality",
                "dataset": "workspace-eval",
                "dataset_version": "1.0.0",
                "summary": {"citation_precision": 0.5},
                "per_query": [],
            }
        )
    )
    c, _ = await make_client(tmp_path)
    async with c:
        listing = (await c.get("/api/v1/evaluation/reports", headers=headers(ALLOWED))).json()
        item = listing["reports"][0]
        assert (item["kind"], item["dataset"], item["dataset_version"]) == (
            "answers",
            "workspace-eval",
            "1.0.0",
        )
        r = await c.get(f"/api/v1/evaluation/reports/{run_id}", headers=headers(ALLOWED))
        assert r.status_code == 200
        assert r.json()["summary"] == {"citation_precision": 0.5}
