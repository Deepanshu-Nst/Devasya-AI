"""Responsible AI routes (m6-m8-integration-contract.md section 5). Owned by the RAI work.

Owners only: every other caller (editor, viewer, non-member) gets 404, so the dashboard is
not discoverable, and ``RESPONSIBLE_AI_ENABLED=false`` turns the routes off (404).

* ``GET /overview``: 30-day counts from stored rows (security events, the caller's agent
  runs and Ask answers, graph edges) plus the retention and screening settings.
* ``GET /security-events``: sanitized events, newest first (``before_id`` pagination).
* ``GET /models``: registry artifacts under ``MODEL_REGISTRY_DIR`` with sha256 verification
  (``devasya_ml.registry``) and whether the running API is configured with / using them.
* ``GET /evaluations``: latest report per kind from ``EVAL_REPORTS_DIR`` (strict run-id
  validation and path containment, as ``api/v1/evaluation.py``). Global reports are also
  gated by ``EVAL_DASHBOARD_ENABLED`` / ``EVAL_DASHBOARD_USER_IDS``: when the caller is not
  allowed, the list is empty with ``enabled=false``.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from devasya_ml.evaluation.report import ReportHeader, is_valid_run_id
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import Integer, Select, and_, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.auth.dependencies import PrincipalDep
from devasya_api.core.config import Settings
from devasya_api.core.errors import NotFoundError
from devasya_api.db.models import (
    AgentRun,
    AgentRunEvent,
    KgEdge,
    KgNode,
    Membership,
    Message,
    SecurityEvent,
)
from devasya_api.db.tenant import TenantSession
from devasya_api.domain.responsible_ai import (
    AgentSummary,
    AskSummary,
    EvaluationList,
    EvaluationSummaryView,
    GraphSummary,
    ModelArtifactView,
    ModelList,
    ResponsibleAIOverview,
    RetentionView,
    SafetySettingsView,
    SecurityEventList,
    SecurityEventView,
    SecuritySummary,
)
from devasya_api.domain.roles import Role

logger = logging.getLogger("devasya_api.responsible_ai")
router = APIRouter(prefix="/workspaces/{workspace_id}/responsible-ai", tags=["responsible-ai"])

WINDOW_DAYS = 30
MAX_REPORT_BYTES = 8 * 1024 * 1024
MAX_REPORT_DIRS = 500


async def require_owner(
    workspace_id: UUID, request: Request, principal: PrincipalDep, session: TenantSession
) -> Settings:
    settings: Settings = request.app.state.settings
    if not settings.responsible_ai_enabled:
        raise NotFoundError
    role = (
        await session.execute(
            select(Membership.role).where(
                Membership.workspace_id == workspace_id, Membership.user_id == principal.user_id
            )
        )
    ).scalar_one_or_none()
    if role != Role.OWNER.value:
        raise NotFoundError
    return settings


OwnerSettings = Annotated[Settings, Depends(require_owner)]


async def _counts(session: AsyncSession, statement: Select[Any]) -> dict[str, int]:
    return {
        str(key) if key is not None else "unknown": int(count)
        for key, count in (await session.execute(statement)).all()
    }


def _grouped(column: Any, *where: Any) -> Select[Any]:
    return select(column, func.count()).where(*where).group_by(column)


@router.get("/overview", response_model=ResponsibleAIOverview)
async def overview(
    workspace_id: UUID, settings: OwnerSettings, principal: PrincipalDep, session: TenantSession
) -> ResponsibleAIOverview:
    now = datetime.now(UTC)
    since = now - timedelta(days=WINDOW_DAYS)

    ev = (SecurityEvent.workspace_id == workspace_id, SecurityEvent.created_at >= since)
    by_category = await _counts(session, _grouped(SecurityEvent.category, *ev))
    security = SecuritySummary(
        total=sum(by_category.values()),
        by_category=by_category,
        by_source=await _counts(session, _grouped(SecurityEvent.source, *ev)),
        by_severity=await _counts(session, _grouped(SecurityEvent.severity, *ev)),
    )

    # RLS: owners read only their own runs and messages.
    runs = (
        AgentRun.workspace_id == workspace_id,
        AgentRun.user_id == principal.user_id,
        AgentRun.created_at >= since,
    )
    by_status = await _counts(session, _grouped(AgentRun.status, *runs))
    verdict = AgentRunEvent.payload["verdict"].astext
    agents = AgentSummary(
        runs=sum(by_status.values()),
        by_status=by_status,
        by_workflow=await _counts(session, _grouped(AgentRun.workflow, *runs)),
        verification_verdicts=await _counts(
            session,
            _grouped(
                verdict,
                AgentRunEvent.workspace_id == workspace_id,
                AgentRunEvent.user_id == principal.user_id,
                AgentRunEvent.type == "verification.completed",
                AgentRunEvent.created_at >= since,
            ),
        ),
    )

    answers = (
        Message.workspace_id == workspace_id,
        Message.user_id == principal.user_id,
        Message.role == "assistant",
        Message.status == "completed",
        Message.created_at >= since,
    )
    meta = Message.metadata_
    row = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(meta["insufficient_evidence"].astext == "true"),
                func.count().filter(meta["retrieval"]["flagged_evidence"].astext.isnot(None)),
                func.coalesce(
                    func.sum(cast(func.coalesce(meta["rejected_citations"].astext, "0"), Integer)),
                    0,
                ),
            ).where(*answers)
        )
    ).one()
    ask = AskSummary(
        answers=int(row[0]),
        abstained=int(row[1]),
        with_flagged_evidence=int(row[2]),
        rejected_citations=int(row[3]),
        by_confidence=await _counts(session, _grouped(meta["confidence"].astext, *answers)),
    )

    edges = (KgEdge.workspace_id == workspace_id,)
    graph = GraphSummary(
        active_nodes=int(
            (
                await session.execute(
                    select(func.count()).where(
                        and_(KgNode.workspace_id == workspace_id, KgNode.status == "active")
                    )
                )
            ).scalar_one()
        ),
        edges_by_status=await _counts(session, _grouped(KgEdge.status, *edges)),
        edges_by_basis=await _counts(
            session, _grouped(KgEdge.basis, *edges, KgEdge.status.in_(("inferred", "confirmed")))
        ),
    )

    return ResponsibleAIOverview(
        generated_at=now,
        window_days=WINDOW_DAYS,
        security=security,
        agents=agents,
        ask=ask,
        graph=graph,
        retention=RetentionView(
            agent_events_days=settings.retention_agent_events_days,
            tool_invocations_days=settings.retention_tool_invocations_days,
            voice_sessions_days=settings.retention_voice_sessions_days,
            security_events_days=settings.retention_security_events_days,
        ),
        safety=SafetySettingsView(
            injection_screening=settings.safety_injection_screening,
            injection_action=settings.safety_injection_action,
            claim_checker=settings.safety_claim_checker,
            nli_model=(
                settings.safety_nli_model if settings.safety_claim_checker == "nli" else None
            ),
        ),
    )


@router.get("/security-events", response_model=SecurityEventList)
async def security_events(
    workspace_id: UUID,
    settings: OwnerSettings,
    session: TenantSession,
    category: Annotated[str | None, Query(max_length=40, pattern=r"^[a-z_]+$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before_id: Annotated[int | None, Query(ge=1)] = None,
) -> SecurityEventList:
    statement = select(SecurityEvent).where(SecurityEvent.workspace_id == workspace_id)
    if category is not None:
        statement = statement.where(SecurityEvent.category == category)
    if before_id is not None:
        statement = statement.where(SecurityEvent.id < before_id)
    rows = (
        (await session.execute(statement.order_by(SecurityEvent.id.desc()).limit(limit + 1)))
        .scalars()
        .all()
    )
    events = [
        SecurityEventView(
            id=r.id,
            category=r.category,
            source=r.source,
            severity=r.severity,
            detector=r.detector,
            details=r.details,
            user_id=str(r.user_id) if r.user_id else None,
            run_id=str(r.run_id) if r.run_id else None,
            created_at=r.created_at,
        )
        for r in rows[:limit]
    ]
    return SecurityEventList(
        events=events, next_before_id=events[-1].id if len(rows) > limit else None
    )


# ------------------------------------------------------------------------------ models
_CHECKSUMS: dict[tuple[str, float, int], Any] = {}


def _records(root: Path) -> list[Any]:
    """Registry records; a weights file is re-hashed only when its size or mtime changed."""
    from devasya_ml.registry import inspect_artifact, list_artifacts, primary_weights

    unverified = list_artifacts(root, verify_checksum=False)
    records = []
    for record in unverified:
        directory = Path(record.path)
        weights = primary_weights(directory) if directory.is_dir() else None
        if weights is None or record.problem is not None:
            records.append(record)
            continue
        stat = weights.stat()
        key = (str(weights.resolve()), stat.st_mtime, stat.st_size)
        cached = _CHECKSUMS.get(key)
        if cached is None:
            cached = inspect_artifact(directory, expected_task=record.task)
            _CHECKSUMS[key] = cached
        records.append(cached)
    return records


def _same_dir(a: Path | None, b: str) -> bool:
    if a is None:
        return False
    try:
        return a.resolve() == Path(b).resolve()
    except OSError:
        return False


@router.get("/models", response_model=ModelList)
async def models(request: Request, settings: OwnerSettings) -> ModelList:
    root = settings.model_registry_dir
    state = request.app.state
    active = {
        "reranker": getattr(getattr(state, "reranker", None), "model_key", None),
        "embedder": getattr(getattr(state, "embedder", None), "model_key", None),
        "classifier": getattr(getattr(state, "classifier", None), "version", None),
    }
    configured_dirs = {
        "reranking": settings.reranker_artifact_dir,
        "embeddings": settings.embedding_artifact_dir,
        "classification": settings.classifier_artifact_dir,
    }
    try:
        records = _records(root) if root.is_dir() else []
    except Exception as exc:  # noqa: BLE001 - a broken registry must not break the page
        logger.warning("model registry unreadable", extra={"error_type": type(exc).__name__})
        records = []
    views = [
        ModelArtifactView(
            task=r.task,
            name=r.name,
            version=r.version,
            model_key=r.model_key,
            base_model=r.base_model,
            dataset_version=r.dataset_version,
            metrics=dict(r.metrics),
            sha256=r.sha256,
            actual_sha256=r.actual_sha256,
            weights_bytes=r.weights_bytes,
            created_at=r.created_at,
            git_sha=r.git_sha,
            valid=r.valid,
            problem=r.problem,
            configured=_same_dir(configured_dirs.get(r.task or ""), r.path),
            active=r.model_key is not None and r.model_key in active.values(),
        )
        for r in records
    ]
    return ModelList(registry_present=root.is_dir(), models=views, active_model_keys=active)


# ------------------------------------------------------------------------------ evaluations
class _Env(BaseModel):
    model_config = ConfigDict(extra="ignore")
    git_sha: str | None = None


class _Header(ReportHeader):
    model_config = ConfigDict(extra="ignore")
    environment: _Env | None = None


def _read_header(root: Path, entry: Path) -> _Header | None:
    if not entry.is_dir() or not is_valid_run_id(entry.name):
        return None
    path = (entry / "report.json").resolve()
    if path.parent.parent != root or not path.is_file():
        return None
    try:
        if path.stat().st_size > MAX_REPORT_BYTES:
            return None
        header = _Header.model_validate_json(path.read_text())
    except (OSError, ValidationError, ValueError):
        logger.warning("skipping unreadable evaluation report", extra={"run_id": entry.name})
        return None
    return header if header.run_id == entry.name else None


@router.get("/evaluations", response_model=EvaluationList)
async def evaluations(settings: OwnerSettings, principal: PrincipalDep) -> EvaluationList:
    if not settings.eval_dashboard_enabled or principal.user_id not in set(
        settings.eval_dashboard_user_ids
    ):
        return EvaluationList(enabled=False, reports=[])
    root = settings.eval_reports_dir.resolve()
    latest: dict[str, _Header] = {}
    if root.is_dir():
        for entry in sorted(root.iterdir())[-MAX_REPORT_DIRS:]:
            header = _read_header(root, entry)
            if header is None:
                continue
            dataset = header.dataset
            if dataset is not None and not isinstance(dataset, str) and not dataset.synthetic:
                continue  # only synthetic datasets are shown
            current = latest.get(header.kind)
            if current is None or header.created_at > current.created_at:
                latest[header.kind] = header
    reports = [
        EvaluationSummaryView(
            kind=h.kind,
            run_id=h.run_id,
            title=h.title,
            dataset=h.dataset_name,
            dataset_version=h.dataset_version_label,
            synthetic=None if h.dataset is None or isinstance(h.dataset, str) else True,
            git_sha=h.environment.git_sha if h.environment else None,
            created_at=h.created_at,
            summary=h.summary,
        )
        for h in sorted(latest.values(), key=lambda h: h.kind)
    ]
    return EvaluationList(enabled=True, reports=reports)
