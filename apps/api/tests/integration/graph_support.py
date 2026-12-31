"""Harness for the knowledge-graph integration tests (real Postgres, RLS, worker path).

Pages are created through the API, blocks are projected as ``devasya_collab`` and the outbox
events are processed by the real worker entry point (``process_outbox_event``), which runs
indexing and then the graph update. Graph rows are read back as ``devasya_worker``.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import text

from tests.integration.knowledge_support import BlockSpec, KnowledgeEnv, Tenant

MEETING = "Meeting notes: battery vendor selection, 18 February 2025"
LOG = "Decision log 2025"
SUPPLIER = "Supplier agreement: VoltCore cells (2023)"
PRD = "PRD: obstacle avoidance v2"
CUSTOMER = "Customer: Harborline Freight"

GRAPH_PAGES: dict[str, list[BlockSpec]] = {
    MEETING: [
        BlockSpec("m0", "Battery vendor selection", "heading"),
        BlockSpec("attendees", "Attendees: Ravi Menon, Ines Duarte, Joaquin Pereira."),
        BlockSpec("h-decision", "Decision", "heading"),
        BlockSpec(
            "decision",
            "Switch the battery cell supplier from VoltCore to Nordcell, effective with the "
            "order of 1 April 2025.",
            "bulletListItem",
            ("Battery vendor selection", "Decision"),
        ),
        BlockSpec("h-actions", "Action items", "heading"),
        BlockSpec(
            "action",
            "Ines Duarte drafts the Nordcell supply contract by 7 March.",
            "bulletListItem",
            ("Battery vendor selection", "Action items"),
        ),
    ],
    LOG: [
        BlockSpec("l0", "Decision log 2025", "heading"),
        BlockSpec(
            "table",
            "Date | Decision | Source\n2025-02-18 | Move battery supplier to Nordcell | "
            "Meeting vendors",
            "table",
            ("Decision log 2025",),
        ),
    ],
    SUPPLIER: [
        BlockSpec("s0", "VoltCore battery cell agreement", "heading"),
        BlockSpec(
            "summary",
            "Signed in 2023 for three years; VoltCore is the sole supplier of battery cells.",
            heading_path=("VoltCore battery cell agreement",),
        ),
    ],
    PRD: [
        BlockSpec("p0", "PRD: obstacle avoidance v2", "heading"),
        BlockSpec("owner", "Product manager: Priya Raman."),
    ],
    CUSTOMER: [
        BlockSpec("c0", "Harborline Freight", "heading"),
        BlockSpec("contact", "Operations director: Elena Marsh.", "bulletListItem"),
        BlockSpec("beta", "Beta access to obstacle avoidance v2 in July."),
    ],
}


async def build_graph(env: KnowledgeEnv, tenant: Tenant) -> None:
    """Index every pending event, then process again so cross-page names link (2 passes)."""
    await env.index_all(tenant)
    for title in tenant.pages:
        await request_reindex(env, tenant, title)
    await env.index_all(tenant)


async def request_reindex(env: KnowledgeEnv, tenant: Tenant, title: str) -> UUID:
    import json
    import uuid

    event_id = uuid.uuid4()
    async with env.worker_sessions() as session, session.begin():
        await session.execute(
            text(
                "INSERT INTO outbox_events (id, workspace_id, actor_user_id, aggregate_type, "
                "aggregate_id, event_type, payload) VALUES (:id, :w, NULL, 'page', :p, "
                "'page.index.requested', CAST(:payload AS jsonb))"
            ),
            {
                "id": event_id,
                "w": tenant.workspace_id,
                "p": tenant.pages[title],
                "payload": json.dumps(
                    {"v": 1, "page_id": str(tenant.pages[title]), "reason": "rebuild"}
                ),
            },
        )
    return event_id


async def process_pending(env: KnowledgeEnv, tenant: Tenant, event_types: tuple[str, ...]) -> None:
    async with env.worker_sessions() as session:
        ids = [
            row[0]
            for row in await session.execute(
                text(
                    "SELECT id FROM outbox_events WHERE workspace_id = :w "
                    "AND processed_at IS NULL AND dead_lettered_at IS NULL "
                    "AND event_type = ANY(:types) ORDER BY created_at, id"
                ),
                {"w": tenant.workspace_id, "types": list(event_types)},
            )
        ]
    for event_id in ids:
        await env.process(event_id)


async def worker_rows(env: KnowledgeEnv, sql: str, **params: Any) -> list[dict[str, Any]]:
    async with env.worker_sessions() as session:
        return [dict(r._mapping) for r in await session.execute(text(sql), params)]


async def node(env: KnowledgeEnv, tenant: Tenant, name: str, status: str = "active") -> Any:
    rows = await worker_rows(
        env,
        "SELECT * FROM kg_nodes WHERE workspace_id = :w AND name = :n AND status = :s",
        w=tenant.workspace_id,
        n=name,
        s=status,
    )
    return rows[0] if rows else None


async def edge_between(
    env: KnowledgeEnv, tenant: Tenant, source: str, etype: str, target: str
) -> Any:
    rows = await worker_rows(
        env,
        """
        SELECT e.* FROM kg_edges e
        JOIN kg_nodes s ON s.id = e.source_node_id JOIN kg_nodes t ON t.id = e.target_node_id
        WHERE e.workspace_id = :w AND s.name = :s AND t.name = :t AND e.type = :type
          AND s.status = 'active' AND t.status = 'active'
        """,
        w=tenant.workspace_id,
        s=source,
        t=target,
        type=etype,
    )
    return rows[0] if rows else None
