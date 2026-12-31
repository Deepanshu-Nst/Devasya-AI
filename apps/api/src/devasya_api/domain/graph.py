"""Knowledge graph API schemas (m6-m8-integration-contract.md section 3)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

EdgeStatus = Literal["inferred", "confirmed", "rejected", "deleted"]
EdgeBasis = Literal["structural", "extracted", "user"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GraphNode(BaseModel):
    id: UUID
    type: str
    custom_type: str | None
    name: str
    aliases: list[str]
    summary: str
    confidence: float
    mention_count: int
    page_id: UUID | None
    extraction_method: str
    model_version: str
    created_at: datetime
    updated_at: datetime


class GraphEdge(BaseModel):
    id: UUID
    source_node_id: UUID
    target_node_id: UUID
    type: str
    status: EdgeStatus
    basis: EdgeBasis
    confidence: float
    weight: float
    extraction_method: str
    model_version: str
    decided_at: datetime | None


class GraphEvidenceItem(BaseModel):
    page_id: UUID
    page_title: str
    route: str
    source_block_id: str | None
    snippet: str
    confidence: float
    extraction_method: str
    model_version: str


class GraphNodeDetail(BaseModel):
    node: GraphNode
    evidence: list[GraphEvidenceItem]
    degree: int
    explanation: str


class GraphEdgeDetail(BaseModel):
    edge: GraphEdge
    source: GraphNode
    target: GraphNode
    evidence: list[GraphEvidenceItem]
    explanation: str


class Subgraph(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    truncated: bool


class EdgeDecision(_Request):
    decision: Literal["confirm", "reject"]


class MergeDecision(_Request):
    decision: Literal["approve", "dismiss"]


class MergeCandidate(BaseModel):
    id: UUID
    node_id: UUID
    duplicate_node_id: UUID
    node: GraphNode
    duplicate: GraphNode
    score: float
    reasons: dict[str, Any]
    status: Literal["open", "approved", "merged", "dismissed"]
    decided_at: datetime | None
    created_at: datetime


class PageExtractionCounts(BaseModel):
    extracted: int = 0
    pending: int = 0
    extracting: int = 0
    failed: int = 0
    skipped: int = 0


class GraphStats(BaseModel):
    nodes_by_type: dict[str, int]
    edges_by_status: dict[str, int]
    pages: PageExtractionCounts
    extractor_version: str | None
    extractor_versions: list[str]
    model_versions: list[str]
    classifier_versions: list[str]
    content_types: dict[str, int]


class GraphInsights(BaseModel):
    central_entities: list[dict[str, Any]]
    communities: list[dict[str, Any]]
    knowledge_gaps: list[dict[str, Any]]
    contradictions: list[dict[str, Any]]
    related_projects: list[dict[str, Any]]
    node_count: int
    edge_count: int
    truncated: bool
    computed_ms: float


class GraphQuery(_Request):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    depth: Annotated[int, Field(ge=1, le=4)] | None = None
    limit: Annotated[int, Field(ge=1, le=500)] | None = None


class LinkedEntityView(BaseModel):
    id: UUID
    type: str
    name: str
    score: float


class GraphFactView(BaseModel):
    """A relationship from the graph. ``inferred`` facts are unverified extractions; they are
    context for finding sources, never citations."""

    edge_id: UUID
    source_id: UUID
    source: str
    type: str
    target_id: UUID
    target: str
    status: EdgeStatus
    confidence: float
    depth: int


class GraphEvidenceView(BaseModel):
    block_id: UUID
    page_id: UUID
    page_title: str
    source_block_id: str | None
    heading_path: list[str]
    excerpt: str
    route: str
    score: float
    via: str
    fact_status: EdgeStatus | None


class GraphRetrieval(BaseModel):
    entities: list[LinkedEntityView]
    facts: list[GraphFactView]
    paths: list[str]
    evidence: list[GraphEvidenceView]
    depth: int
    truncated: bool
    timings_ms: dict[str, float]


class GraphContextFact(BaseModel):
    source: str
    type: str
    target: str
    status: EdgeStatus
    confidence: float


class SourceExplanationView(BaseModel):
    """Why a source was retrieved: channels, ranks, graph path, rerank score."""

    block_id: UUID
    channels: list[str]
    lexical_rank: int | None
    semantic_rank: int | None
    hybrid_rank: int | None
    graph_rank: int | None
    graph_path: str | None
    graph_fact_status: str | None
    fused_score: float
    rerank_score: float | None
    rank: int


class GraphContext(BaseModel):
    """Graph context of an Ask answer (sent before tokens; never a citation)."""

    used: bool
    entities: list[LinkedEntityView]
    facts: list[GraphContextFact]
    explanations: list[SourceExplanationView]
    truncated: bool = False
