"""M7 knowledge graph, M6 agent subtasks and M8 security events (migration 0007).

Query-only mappings. Writes use Core ``insert()``/``update()`` with explicit columns because
``devasya_app`` and ``devasya_worker`` hold column-level privileges. ``devasya_app`` cannot
read ``kg_nodes.name_embedding`` / ``embedding_model_key``: select explicit columns.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, DateTime, Float, Integer, Text, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from devasya_api.db.base import Base
from devasya_api.db.models.knowledge import EMBEDDING_DIMENSIONS

_TS = DateTime(timezone=True)


class AgentSubtask(Base):
    __tablename__ = "agent_subtasks"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    run_id: Mapped[UUID] = mapped_column()
    workspace_id: Mapped[UUID] = mapped_column()
    user_id: Mapped[UUID] = mapped_column()
    key: Mapped[str] = mapped_column(Text)
    agent: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    depends_on: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    output: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error_code: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(_TS)
    completed_at: Mapped[datetime | None] = mapped_column(_TS)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))


class KgNode(Base):
    __tablename__ = "kg_nodes"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column()
    type: Mapped[str] = mapped_column(Text)
    custom_type: Mapped[str | None] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    normalized_name: Mapped[str] = mapped_column(Text)
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))
    summary: Mapped[str] = mapped_column(Text, server_default=text("''"))
    properties: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    page_id: Mapped[UUID | None] = mapped_column()
    status: Mapped[str] = mapped_column(Text, server_default=text("'active'"))
    merged_into_id: Mapped[UUID | None] = mapped_column()
    confidence: Mapped[float] = mapped_column(Float, server_default=text("0.5"))
    mention_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    extraction_method: Mapped[str] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(Text)
    # Worker-only columns (devasya_app has no SELECT privilege on them).
    name_embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embedding_model_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    deleted_at: Mapped[datetime | None] = mapped_column(_TS)


class KgEdge(Base):
    __tablename__ = "kg_edges"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column()
    source_node_id: Mapped[UUID] = mapped_column()
    target_node_id: Mapped[UUID] = mapped_column()
    type: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'inferred'"))
    basis: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, server_default=text("0.5"))
    weight: Mapped[float] = mapped_column(Float, server_default=text("1"))
    properties: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    extraction_method: Mapped[str] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[UUID | None] = mapped_column()
    decided_at: Mapped[datetime | None] = mapped_column(_TS)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    deleted_at: Mapped[datetime | None] = mapped_column(_TS)


class KgEvidence(Base):
    __tablename__ = "kg_evidence"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column()
    node_id: Mapped[UUID | None] = mapped_column()
    edge_id: Mapped[UUID | None] = mapped_column()
    page_id: Mapped[UUID] = mapped_column()
    source_block_id: Mapped[str | None] = mapped_column(Text)
    snippet: Mapped[str] = mapped_column(Text, server_default=text("''"))
    extraction_method: Mapped[str] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, server_default=text("0.5"))
    page_version: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))


class KgPageState(Base):
    __tablename__ = "kg_page_state"

    page_id: Mapped[UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column()
    extracted_version: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text, server_default=text("'pending'"))
    content_type: Mapped[str | None] = mapped_column(Text)
    content_type_confidence: Mapped[float | None] = mapped_column(Float)
    classifier_version: Mapped[str | None] = mapped_column(Text)
    extractor_version: Mapped[str | None] = mapped_column(Text)
    entity_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    edge_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error_code: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))


class KgMergeCandidate(Base):
    __tablename__ = "kg_merge_candidates"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    workspace_id: Mapped[UUID] = mapped_column()
    node_id: Mapped[UUID] = mapped_column()
    duplicate_node_id: Mapped[UUID] = mapped_column()
    score: Mapped[float] = mapped_column(Float)
    reasons: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'open'"))
    decided_by: Mapped[UUID | None] = mapped_column()
    decided_at: Mapped[datetime | None] = mapped_column(_TS)
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
    updated_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))


class SecurityEvent(Base):
    __tablename__ = "security_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column()
    user_id: Mapped[UUID | None] = mapped_column()
    run_id: Mapped[UUID | None] = mapped_column()
    category: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(Text)
    detector: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(_TS, server_default=text("now()"))
