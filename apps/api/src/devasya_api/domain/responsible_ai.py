"""Responsible AI dashboard schemas (m6-m8-integration-contract.md section 5).

Every number comes from stored rows (security events, agent runs, messages, graph edges) or
report files; nothing is estimated. ``scope`` says whose rows a figure covers: RLS lets an
owner read every security event and graph edge of the workspace but only their *own*
conversations and agent runs.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Scope = Literal["workspace", "own"]


class SecuritySummary(BaseModel):
    scope: Scope = "workspace"
    total: int
    by_category: dict[str, int]
    by_source: dict[str, int]
    by_severity: dict[str, int]


class AgentSummary(BaseModel):
    scope: Scope = "own"
    runs: int
    by_status: dict[str, int]
    by_workflow: dict[str, int]
    verification_verdicts: dict[str, int]


class AskSummary(BaseModel):
    scope: Scope = "own"
    answers: int
    abstained: int
    by_confidence: dict[str, int]
    with_flagged_evidence: int
    rejected_citations: int


class GraphSummary(BaseModel):
    scope: Scope = "workspace"
    active_nodes: int
    edges_by_status: dict[str, int]
    edges_by_basis: dict[str, int]


class RetentionView(BaseModel):
    agent_events_days: int
    tool_invocations_days: int
    voice_sessions_days: int
    security_events_days: int


class SafetySettingsView(BaseModel):
    injection_screening: bool
    injection_action: str
    claim_checker: str
    nli_model: str | None


class ResponsibleAIOverview(BaseModel):
    generated_at: datetime
    window_days: int
    security: SecuritySummary
    agents: AgentSummary
    ask: AskSummary
    graph: GraphSummary
    retention: RetentionView
    safety: SafetySettingsView


class SecurityEventView(BaseModel):
    id: int
    category: str
    source: str
    severity: str
    detector: str
    details: dict[str, Any]
    user_id: str | None
    run_id: str | None
    created_at: datetime


class SecurityEventList(BaseModel):
    events: list[SecurityEventView]
    next_before_id: int | None = Field(
        default=None, description="Pass as before_id to get the next (older) page."
    )


class ModelArtifactView(BaseModel):
    task: str | None
    name: str | None
    version: str | None
    model_key: str | None
    base_model: str | None
    dataset_version: str | None
    metrics: dict[str, float]
    sha256: str | None
    actual_sha256: str | None
    weights_bytes: int | None
    created_at: datetime | None
    git_sha: str | None
    valid: bool
    problem: str | None
    configured: bool = Field(description="A *_ARTIFACT_DIR setting points at this artifact.")
    active: bool = Field(description="The running API reports this artifact's model key.")


class ModelList(BaseModel):
    registry_present: bool
    models: list[ModelArtifactView]
    active_model_keys: dict[str, str | None]


class EvaluationSummaryView(BaseModel):
    kind: str
    run_id: str
    title: str
    dataset: str | None
    dataset_version: str | None
    synthetic: bool | None
    git_sha: str | None
    created_at: datetime
    summary: dict[str, float | str]


class EvaluationList(BaseModel):
    enabled: bool = Field(description="False when EVAL_DASHBOARD_* does not allow the caller.")
    reports: list[EvaluationSummaryView]
