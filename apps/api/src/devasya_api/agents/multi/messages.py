"""Typed messages exchanged between the agents of a supervisor workflow.

Agents never talk to each other in free text. Each agent returns one of these models (as
strict JSON validated by pydantic, unknown fields rejected); the supervisor graph stores it
in the checkpointed state and hands it to dependent subtasks as data. Fields documented as
*runtime-owned* are overwritten by the runtime from what actually happened (real tool
results, real changeset ids); whatever a model writes there is ignored.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

SubtaskKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_.-]{0,39}$")]
WorkerAgent = Literal["research", "knowledge", "planning", "execution"]
AgentName = Literal["supervisor", "research", "knowledge", "planning", "execution", "verification"]
Text200 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text500 = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Ref = Annotated[str, StringConstraints(pattern=r"^S\d{1,4}$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------------------ supervisor
class Subtask(_Strict):
    key: SubtaskKey
    agent: WorkerAgent
    title: Text200
    depends_on: Annotated[list[SubtaskKey], Field(max_length=16)] = Field(default_factory=list)
    # Small structured inputs (for example ``{"page_id": "..."}``); never instructions.
    inputs: dict[str, Any] = Field(default_factory=dict)


class SupervisorPlan(_Strict):
    subtasks: Annotated[list[Subtask], Field(min_length=1, max_length=16)]
    rationale: Annotated[str, StringConstraints(max_length=500)] = ""


# ------------------------------------------------------------------------------ research
class Fact(_Strict):
    statement: Text500
    # Evidence labels of the producing subtask (``S1``...). Unknown labels are removed by
    # the runtime and reported as citation problems.
    evidence_refs: Annotated[list[Ref], Field(max_length=10)] = Field(default_factory=list)
    # ``inferred``: derived from extracted graph relationships, never a citation.
    status: Literal["supported", "inferred"] = "supported"


class Entity(_Strict):
    name: Text200
    type: Annotated[str, StringConstraints(max_length=40)] = "concept"
    node_id: UUID | None = None


class ResearchFindings(_Strict):
    facts: Annotated[list[Fact], Field(max_length=30)] = Field(default_factory=list)
    entities: Annotated[list[Entity], Field(max_length=30)] = Field(default_factory=list)
    open_questions: Annotated[list[Text200], Field(max_length=10)] = Field(default_factory=list)


# ------------------------------------------------------------------------------ knowledge
class RelatedPage(_Strict):
    page_id: UUID
    title: Annotated[str, StringConstraints(max_length=200)] = ""
    reason: Annotated[str, StringConstraints(max_length=300)] = ""


class Duplicate(_Strict):
    page_id: UUID
    duplicate_of: UUID | None = None
    reason: Annotated[str, StringConstraints(max_length=300)] = ""


class Conflict(_Strict):
    statement: Text500
    evidence_refs: Annotated[list[Ref], Field(max_length=10)] = Field(default_factory=list)


class ProposedUpdate(_Strict):
    page_id: UUID | None = None
    summary: Text200


class KnowledgeReport(_Strict):
    related_pages: Annotated[list[RelatedPage], Field(max_length=20)] = Field(default_factory=list)
    duplicates: Annotated[list[Duplicate], Field(max_length=20)] = Field(default_factory=list)
    conflicts: Annotated[list[Conflict], Field(max_length=20)] = Field(default_factory=list)
    proposed_updates: Annotated[list[ProposedUpdate], Field(max_length=10)] = Field(
        default_factory=list
    )
    # runtime-owned: changesets this subtask actually proposed through a write tool
    proposed_changesets: list[UUID] = Field(default_factory=list)


# ------------------------------------------------------------------------------ planning
class PlannedTask(_Strict):
    key: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,29}$")]
    title: Text200
    depends_on: Annotated[list[str], Field(max_length=16)] = Field(default_factory=list)
    tool: Annotated[str, StringConstraints(max_length=100)] | None = None


class TaskPlan(_Strict):
    objective: Text500
    tasks: Annotated[list[PlannedTask], Field(min_length=1, max_length=16)]
    blockers: Annotated[list[Text200], Field(max_length=10)] = Field(default_factory=list)
    missing_info: Annotated[list[Text200], Field(max_length=10)] = Field(default_factory=list)


# ------------------------------------------------------------------------------ execution
class ExecutedStep(_Strict):
    tool: str
    ok: bool
    error_code: str | None = None
    changeset_id: UUID | None = None


class ExecutionReport(_Strict):
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""
    blocked: Annotated[list[Text200], Field(max_length=10)] = Field(default_factory=list)
    # runtime-owned
    steps: list[ExecutedStep] = Field(default_factory=list)
    changeset_ids: list[UUID] = Field(default_factory=list)


# ------------------------------------------------------------------------------ verification
class VerificationReport(_Strict):
    verdict: Literal["pass", "revise", "fail"]
    unsupported_claims: list[str] = Field(default_factory=list)
    citation_problems: list[str] = Field(default_factory=list)
    confidence: Annotated[float, Field(ge=0, le=1)]
    checked_claims: int = 0
    round: int = 0
    method: str = ""


# ------------------------------------------------------------------------------ agent protocol
class AgentAction(_Strict):
    """One iteration of a worker agent: call one permitted tool, or finish with the output."""

    action: Literal["tool", "finish"]
    tool: Annotated[str, StringConstraints(max_length=100)] | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] | None = None
    reason: Annotated[str, StringConstraints(max_length=300)] | None = None


OUTPUT_MODELS: dict[str, type[BaseModel]] = {
    "research": ResearchFindings,
    "knowledge": KnowledgeReport,
    "planning": TaskPlan,
    "execution": ExecutionReport,
}

# Fields a model cannot set (the runtime fills them).
RUNTIME_FIELDS: dict[str, tuple[str, ...]] = {
    "knowledge": ("proposed_changesets",),
    "execution": ("steps", "changeset_ids"),
}
