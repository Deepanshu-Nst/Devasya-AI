"""Evaluation dashboard against the real app stack (real JWT verification and database)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI

from devasya_api.core.config import Settings
from tests.integration.conftest import Actor, Api
from tests.unit.evaluation_support import write_report

pytestmark = pytest.mark.integration
RUN = "retrieval-20260701T000000Z-abc1234"


@pytest.fixture
def reports(tmp_path: Path) -> Path:
    write_report(tmp_path, RUN)
    return tmp_path


def configure(
    app: FastAPI, settings: Settings, reports: Path, allowed: list[Any], enabled: bool
) -> None:
    app.state.settings = settings.model_copy(
        update={
            "eval_dashboard_enabled": enabled,
            "eval_dashboard_user_ids": allowed,
            "eval_reports_dir": reports,
        }
    )


async def test_allowed_user_sees_reports_after_real_bootstrap(
    app: FastAPI, api: Api, settings: Settings, make_actor: Any, reports: Path
) -> None:
    actor: Actor = make_actor("Evaluator")
    await api.bootstrap(actor)
    configure(app, settings, reports, [actor.user_id], True)
    listing = await api.get(actor, "/evaluation/reports")
    assert listing.status_code == 200
    assert [r["run_id"] for r in listing.json()["reports"]] == [RUN]
    detail = await api.get(actor, f"/evaluation/reports/{RUN}")
    assert detail.status_code == 200
    assert detail.json()["kind"] == "retrieval"


async def test_other_workspace_member_and_disabled_flag_get_404(
    app: FastAPI, api: Api, settings: Settings, make_actor: Any, reports: Path
) -> None:
    allowed: Actor = make_actor("Evaluator")
    other: Actor = make_actor("Other")
    await api.bootstrap(allowed)
    await api.bootstrap(other)
    configure(app, settings, reports, [allowed.user_id], True)
    assert (await api.get(other, "/evaluation/reports")).status_code == 404
    assert (await api.get(other, f"/evaluation/reports/{RUN}")).status_code == 404
    configure(app, settings, reports, [allowed.user_id], False)
    assert (await api.get(allowed, "/evaluation/reports")).status_code == 404


async def test_traversal_is_rejected(
    app: FastAPI, api: Api, settings: Settings, make_actor: Any, reports: Path
) -> None:
    actor: Actor = make_actor("Evaluator")
    configure(app, settings, reports, [actor.user_id], True)
    for bad in ("..", "%2e%2e%2f%2e%2e%2fetc%2fpasswd", "a%2fb"):
        r = await api.get(actor, f"/evaluation/reports/{bad}")
        assert r.status_code == 404
