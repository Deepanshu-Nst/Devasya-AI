"""Responsible AI dashboard API: owner only (404 for editor, viewer, non-member), numbers
from stored rows and files only."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy import text

from devasya_api.core.config import Settings
from devasya_api.safety.events import record_security_event
from tests.integration.conftest import Api, World
from tests.unit.evaluation_support import write_report

pytestmark = pytest.mark.integration

BASE = "/workspaces/{ws}/responsible-ai"
ROUTES = ("/overview", "/security-events", "/models", "/evaluations")


def _artifact(root: Path, task: str, version: str, *, tamper: bool = False) -> None:
    folder = root / task / version
    folder.mkdir(parents=True)
    weights = b"synthetic-test-weights"
    (folder / "model.safetensors").write_bytes(weights)
    digest = hashlib.sha256(weights if not tamper else b"other").hexdigest()
    (folder / "artifact.json").write_text(
        json.dumps(
            {
                "name": f"test-{task}",
                "version": version,
                "task": task,
                "base_model": "base/model",
                "dataset_version": "workspace-eval@1.0.0",
                "metrics": {"ndcg@10": 0.5},
                "created_at": datetime(2026, 7, 1, tzinfo=UTC).isoformat(),
                "git_sha": "abc1234",
                "weights_sha256": digest,
            }
        )
    )


def _configure(app: FastAPI, settings: Settings, tmp_path: Path, **update: Any) -> Settings:
    configured = settings.model_copy(
        update={
            "model_registry_dir": tmp_path / "artifacts",
            "eval_reports_dir": tmp_path / "reports",
            **update,
        }
    )
    app.state.settings = configured
    return configured


async def test_only_owners_see_the_dashboard(
    world: World, api: Api, app: FastAPI, settings: Settings, tmp_path: Path
) -> None:
    _configure(app, settings, tmp_path)
    for route in ROUTES:
        path = BASE.format(ws=world.ws_a) + route
        assert (await api.get(world.a, path)).status_code == 200, route
        for other in (world.editor, world.viewer, world.b):
            assert (await api.get(other, path)).status_code == 404, (route, other.name)
    _configure(app, settings, tmp_path, responsible_ai_enabled=False)
    assert (await api.get(world.a, BASE.format(ws=world.ws_a) + "/overview")).status_code == 404


async def test_overview_counts_stored_rows(
    world: World, api: Api, app: FastAPI, settings: Settings, tmp_path: Path, as_user: Any
) -> None:
    _configure(app, settings, tmp_path)
    empty = (await api.get(world.a, BASE.format(ws=world.ws_a) + "/overview")).json()
    assert empty["security"]["total"] == 0
    assert empty["agents"]["runs"] == 0
    assert empty["ask"]["answers"] == 0
    assert empty["retention"]["security_events_days"] == settings.retention_security_events_days
    assert empty["safety"]["injection_action"] == settings.safety_injection_action

    async with as_user(world.editor.user_id) as s:
        for source in ("ask", "ask", "mcp_client"):
            await record_security_event(
                s,
                workspace_id=world.ws_a,
                user_id=world.editor.user_id,
                category="prompt_injection",
                source=source,
                severity="medium",
                detector="patterns-v2",
                details={"flagged_blocks": 1},
            )
    async with as_user(world.a.user_id) as s:
        await s.execute(
            text(
                "INSERT INTO agent_runs (workspace_id, user_id, request, thread_id, workflow) "
                "VALUES (:w, :u, 'r', :t, 'research')"
            ),
            {"w": world.ws_a, "u": world.a.user_id, "t": f"t-{world.ws_a.hex}"},
        )
    body = (await api.get(world.a, BASE.format(ws=world.ws_a) + "/overview")).json()
    assert body["security"]["total"] == 3
    assert body["security"]["by_source"] == {"ask": 2, "mcp_client": 1}
    assert body["security"]["by_category"] == {"prompt_injection": 3}
    assert body["agents"]["by_workflow"] == {"research": 1}
    assert body["agents"]["scope"] == "own"
    # Workspace B's owner sees none of A's events in B.
    other = (await api.get(world.b, BASE.format(ws=world.ws_b) + "/overview")).json()
    assert other["security"]["total"] == 0


async def test_security_events_pagination_and_filter(
    world: World, api: Api, app: FastAPI, settings: Settings, tmp_path: Path, as_user: Any
) -> None:
    _configure(app, settings, tmp_path)
    async with as_user(world.a.user_id) as s:
        for category in ("prompt_injection", "tool_denied", "prompt_injection"):
            await record_security_event(
                s,
                workspace_id=world.ws_a,
                user_id=world.a.user_id,
                category=category,
                source="agent",
                severity="low",
                detector="registry",
                details={"tool": "archive_page", "text": "never stored"},
            )
    path = BASE.format(ws=world.ws_a) + "/security-events"
    first = (await api.get(world.a, path, limit=2)).json()
    assert len(first["events"]) == 2
    assert first["next_before_id"] is not None
    rest = (await api.get(world.a, path, limit=2, before_id=first["next_before_id"])).json()
    assert len(rest["events"]) == 1
    assert rest["next_before_id"] is None
    only = (await api.get(world.a, path, category="tool_denied")).json()["events"]
    assert [e["category"] for e in only] == ["tool_denied"]
    assert only[0]["details"] == {"tool": "archive_page"}
    assert (await api.get(world.a, path, category="Bad Value")).status_code == 422


async def test_models_verify_checksums(
    world: World, api: Api, app: FastAPI, settings: Settings, tmp_path: Path
) -> None:
    _artifact(tmp_path / "artifacts", "reranking", "0.1.0")
    _artifact(tmp_path / "artifacts", "classification", "0.2.0", tamper=True)
    _configure(
        app,
        settings,
        tmp_path,
        reranker_artifact_dir=tmp_path / "artifacts" / "reranking" / "0.1.0",
    )
    body = (await api.get(world.a, BASE.format(ws=world.ws_a) + "/models")).json()
    assert body["registry_present"] is True
    by_task = {m["task"]: m for m in body["models"]}
    assert by_task["reranking"]["valid"] is True
    assert by_task["reranking"]["configured"] is True
    assert by_task["reranking"]["sha256"] == by_task["reranking"]["actual_sha256"]
    assert by_task["classification"]["valid"] is False
    assert by_task["classification"]["problem"] == "weights checksum mismatch"
    assert by_task["classification"]["configured"] is False
    _configure(app, settings, tmp_path, model_registry_dir=tmp_path / "missing")
    empty = (await api.get(world.a, BASE.format(ws=world.ws_a) + "/models")).json()
    assert empty == {
        "registry_present": False,
        "models": [],
        "active_model_keys": empty["active_model_keys"],
    }


async def test_evaluations_latest_per_kind_gated_and_contained(
    world: World, api: Api, app: FastAPI, settings: Settings, tmp_path: Path
) -> None:
    reports = tmp_path / "reports"
    write_report(reports, "retrieval-20260701T000000Z-abc1234", day=1)
    write_report(reports, "retrieval-20260702T000000Z-abc1234", day=2)
    (reports / "bad..name").mkdir()
    (reports / "broken-1").mkdir()
    (reports / "broken-1" / "report.json").write_text("{not json")
    path = BASE.format(ws=world.ws_a) + "/evaluations"

    _configure(app, settings, tmp_path, eval_dashboard_enabled=False)
    gated = (await api.get(world.a, path)).json()
    assert gated == {"enabled": False, "reports": []}

    _configure(
        app,
        settings,
        tmp_path,
        eval_dashboard_enabled=True,
        eval_dashboard_user_ids=[world.a.user_id],
    )
    body = (await api.get(world.a, path)).json()
    assert body["enabled"] is True
    assert [r["run_id"] for r in body["reports"]] == ["retrieval-20260702T000000Z-abc1234"]
    report = body["reports"][0]
    assert report["git_sha"] == "abc1234"
    assert report["synthetic"] is True
    assert report["summary"]["best_mode"] == "hybrid"
