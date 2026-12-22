"""Evaluation dashboard API (contract section 8).

Read-only access to report artifacts written by ``python -m devasya_api.evaluation``. The
routes answer 404 (not 403) unless ``EVAL_DASHBOARD_ENABLED`` is true and the caller's user
id is listed in ``EVAL_DASHBOARD_USER_IDS``, so the feature is not discoverable. Reports hold
aggregate metrics and synthetic query ids only. ``run_id`` is validated against a strict
pattern and the resolved path must stay inside ``EVAL_REPORTS_DIR``.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from devasya_ml.evaluation.report import ReportHeader, is_valid_run_id
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ValidationError

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.core.config import Settings
from devasya_api.core.errors import NotFoundError

logger = logging.getLogger("devasya_api.evaluation")
router = APIRouter(prefix="/evaluation", tags=["evaluation"])

MAX_REPORT_BYTES = 8 * 1024 * 1024
MAX_REPORTS = 200


class ReportListItem(BaseModel):
    run_id: str
    created_at: datetime
    kind: str
    title: str
    dataset: str | None
    dataset_version: str | None
    summary: dict[str, float | str]


class ReportList(BaseModel):
    reports: list[ReportListItem]


def _not_found() -> NotFoundError:
    return NotFoundError()


async def require_dashboard(request: Request, principal: PrincipalDep) -> Settings:
    settings: Settings = request.app.state.settings
    if not settings.eval_dashboard_enabled or principal.user_id not in set(
        settings.eval_dashboard_user_ids
    ):
        raise _not_found()
    return settings


DashboardSettings = Annotated[Settings, Depends(require_dashboard)]


def _report_file(reports_dir: Path, run_id: str) -> Path:
    if not is_valid_run_id(run_id):
        raise _not_found()
    root = reports_dir.resolve()
    path = (root / run_id / "report.json").resolve()
    if path.parent.parent != root or not path.is_file():
        raise _not_found()
    return path


@router.get("/reports", response_model=ReportList)
async def list_reports(settings: DashboardSettings) -> ReportList:
    root = settings.eval_reports_dir
    items: list[ReportListItem] = []
    if root.is_dir():
        for entry in sorted(root.iterdir())[-MAX_REPORTS:]:
            if not entry.is_dir() or not is_valid_run_id(entry.name):
                continue
            file = entry / "report.json"
            try:
                if not file.is_file() or file.stat().st_size > MAX_REPORT_BYTES:
                    continue
                report = ReportHeader.model_validate_json(file.read_text())
            except (OSError, ValidationError):
                logger.warning(
                    "skipping unreadable evaluation report", extra={"run_id": entry.name}
                )
                continue
            if report.run_id != entry.name:
                continue
            items.append(
                ReportListItem(
                    run_id=report.run_id,
                    created_at=report.created_at,
                    kind=report.kind,
                    title=report.title,
                    dataset=report.dataset_name,
                    dataset_version=report.dataset_version_label,
                    summary=report.summary,
                )
            )
    items.sort(key=lambda item: item.created_at, reverse=True)
    return ReportList(reports=items)


@router.get("/reports/{run_id}")
async def get_report(run_id: str, settings: DashboardSettings) -> dict[str, Any]:
    path = _report_file(settings.eval_reports_dir, run_id)
    if path.stat().st_size > MAX_REPORT_BYTES:
        raise _not_found()
    try:
        ReportHeader.model_validate_json(path.read_text())
        payload: dict[str, Any] = json.loads(path.read_text())
    except (OSError, ValueError):
        raise _not_found() from None
    return payload
