"""Agent run schemas (m4-m5-integration-contract.md section 1)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

AgentRunStatus = Literal[
    "queued", "planning", "running", "waiting_approval", "completed", "failed", "cancelled"
]
RunSource = Literal["web", "voice", "mcp"]
# M6 (m6-m8-integration-contract.md section 2). ``delegate`` is the M4 single-agent graph.
Workflow = Literal["delegate", "research", "plan_execute", "maintenance", "complex"]
SubtaskStatus = Literal["pending", "running", "done", "failed", "skipped", "cancelled"]
StepStatus = Literal["pending", "running", "done", "failed", "skipped"]

TERMINAL_STATUSES: frozenset[str] = frozenset({"completed", "failed", "cancelled"})
ACTIVE_STATUSES: tuple[str, ...] = ("queued", "planning", "running")

IdempotencyKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{8,128}$")]


class AgentRunCreate(BaseModel):
    """``POST /workspaces/{ws}/agent/runs`` body. Unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")

    request: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    conversation_id: UUID | None = None
    idempotency_key: IdempotencyKey | None = None
    workflow: Workflow = "delegate"
    # maintenance: the page whose new content is processed (required there); stored in
    # ``agent_runs.context``.
    page_id: UUID | None = None

    @model_validator(mode="after")
    def _maintenance_needs_page(self) -> AgentRunCreate:
        if self.workflow == "maintenance" and self.page_id is None:
            raise ValueError("the maintenance workflow needs page_id")
        return self


class PlanStep(BaseModel):
    index: int
    title: Annotated[str, StringConstraints(max_length=200)]
    tool: str | None = None
    status: StepStatus = "pending"


class AgentCitation(BaseModel):
    """M3 citation shape; ``available`` is false when the block no longer exists."""

    ref: str
    ordinal: int = 0
    page_id: UUID
    block_id: UUID | None = None
    source_block_id: str | None = None
    source_revision: int | None = None
    page_title: str = ""
    heading_path: list[str] = Field(default_factory=list)
    excerpt: str = ""
    route: str = ""
    available: bool = True


class RunSteps(BaseModel):
    done: int = 0
    failed: int = 0
    not_run: int = 0


class RunResult(BaseModel):
    citations: list[AgentCitation] = Field(default_factory=list)
    changeset_ids: list[UUID] = Field(default_factory=list)
    answer: str | None = None
    # M9: truthful outcome of a finished graph (None for runs finished before M9).
    outcome: Literal["succeeded", "partial", "failed"] | None = None
    steps: RunSteps | None = None


class RunUsage(BaseModel):
    steps: int = 0
    tool_calls: int = 0
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    external_calls: int = 0


class RunLimits(BaseModel):
    max_steps: int
    max_tool_calls: int
    max_llm_calls: int
    token_budget: int
    max_external_calls: int
    timeout_seconds: float
    max_retries: int


class AgentRun(BaseModel):
    id: UUID
    workspace_id: UUID
    conversation_id: UUID | None
    source: RunSource
    workflow: Workflow = "delegate"
    context: dict[str, Any] = Field(default_factory=dict)
    request: str
    status: AgentRunStatus
    current_step: str | None
    plan: list[PlanStep]
    summary: str | None
    result: RunResult
    usage: RunUsage
    limits: dict[str, Any]
    error_code: str | None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class AgentRunEvent(BaseModel):
    seq: int
    type: str
    payload: dict[str, Any]
    created_at: datetime


class ToolCallView(BaseModel):
    """Audit view of one tool invocation. Arguments are never returned."""

    id: UUID
    tool_name: str
    origin: str
    permission: str
    status: str
    error_code: str | None
    duration_ms: int | None
    changeset_id: UUID | None
    created_at: datetime


class RunChangeset(BaseModel):
    """Changeset summary embedded in a run detail (same fields as ``ChangesetSummary``)."""

    id: UUID
    workspace_id: UUID
    page_id: UUID | None
    page_title: str | None = None
    agent_run_id: UUID | None
    origin: str
    operation_type: str
    status: str
    summary: str
    error_code: str | None
    reverts_changeset_id: UUID | None
    reverted_by_changeset_id: UUID | None
    created_at: datetime
    approved_at: datetime | None
    applied_at: datetime | None
    reverted_at: datetime | None


class AgentSubtaskView(BaseModel):
    """One supervisor subtask (multi-agent workflows). ``output`` is the agent's typed,
    sanitized output (at most 64 KB)."""

    id: UUID
    key: str
    agent: str
    title: str
    depends_on: list[str]
    status: SubtaskStatus
    attempts: int
    error_code: str | None
    output: dict[str, Any]
    started_at: datetime | None
    completed_at: datetime | None


class AgentRunDetail(BaseModel):
    run: AgentRun
    events: list[AgentRunEvent]
    tool_calls: list[ToolCallView]
    changesets: list[RunChangeset]
    subtasks: list[AgentSubtaskView] = Field(default_factory=list)
