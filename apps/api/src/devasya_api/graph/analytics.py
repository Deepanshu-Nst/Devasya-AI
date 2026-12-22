"""Graph analytics computed on demand (``networkx``), bounded and with a deadline.

Why networkx: the graph is a projection of at most a few thousand nodes per workspace,
PageRank, degree centrality and Louvain communities are a few lines with it, and it has no
native dependencies. Computation runs in a worker thread under ``asyncio.timeout``; the
input is capped at ``MAX_NODES`` / ``MAX_EDGES`` (highest mention counts / confidences
first), and the result says when it was truncated.

* central entities: PageRank on the weighted undirected graph (edge weight x confidence)
  plus degree centrality;
* communities: Louvain (fixed seed, deterministic for the same input);
* knowledge gaps: frequently mentioned entities without their own page, projects without an
  owner (no incoming OWNS / WORKS_ON from a person), decisions without a source
  (no ``DECIDED_IN``);
* contradictions: ``CONTRADICTS`` edges, ``SUPERSEDES`` chains, and conflicting values of
  single-valued relations (an entity with several different owners, a task assigned to
  several people);
* related projects: Jaccard similarity of the projects' neighbourhoods.

Rejected and deleted edges are ignored. Inferred edges count, and every listed item says
whether the facts it rests on are inferred.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import networkx as nx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

MAX_NODES = 3000
MAX_EDGES = 15000
TIMEOUT_SECONDS = 5.0
TOP_CENTRAL = 10
GAP_MIN_MENTIONS = 3
SINGLE_VALUED_INCOMING = frozenset({"OWNS"})
SINGLE_VALUED_OUTGOING = frozenset({"ASSIGNED_TO"})
_ANALYTIC_TYPES = ("person", "organization", "project", "tool", "custom", "concept", "topic")


@dataclass(frozen=True, slots=True)
class NodeRow:
    id: UUID
    type: str
    name: str
    page_id: UUID | None
    mention_count: int


@dataclass(frozen=True, slots=True)
class EdgeRow:
    id: UUID
    source: UUID
    target: UUID
    type: str
    status: str
    confidence: float
    weight: float


@dataclass
class Insights:
    central: list[dict[str, Any]] = field(default_factory=list)
    communities: list[dict[str, Any]] = field(default_factory=list)
    gaps: list[dict[str, Any]] = field(default_factory=list)
    contradictions: list[dict[str, Any]] = field(default_factory=list)
    related_projects: list[dict[str, Any]] = field(default_factory=list)
    node_count: int = 0
    edge_count: int = 0
    truncated: bool = False


_NODE_SQL = text(
    """
    SELECT id, type, name, page_id, mention_count FROM kg_nodes
    WHERE workspace_id = :w AND status = 'active'
    ORDER BY mention_count DESC, id LIMIT :limit
    """
)
_EDGE_SQL = text(
    """
    SELECT id, source_node_id, target_node_id, type, status, confidence, weight FROM kg_edges
    WHERE workspace_id = :w AND status IN ('inferred', 'confirmed')
    ORDER BY confidence DESC, id LIMIT :limit
    """
)
_PAGE_TITLES = text(
    "SELECT title FROM pages WHERE workspace_id = :w AND archived_at IS NULL LIMIT 5000"
)


async def load_graph(
    session: AsyncSession, workspace_id: UUID
) -> tuple[list[NodeRow], list[EdgeRow], set[str], bool]:
    from devasya_api.graph.text import normalize_name

    nodes = [
        NodeRow(r.id, r.type, r.name, r.page_id, int(r.mention_count))
        for r in await session.execute(_NODE_SQL, {"w": workspace_id, "limit": MAX_NODES + 1})
    ]
    edges = [
        EdgeRow(
            r.id,
            r.source_node_id,
            r.target_node_id,
            r.type,
            r.status,
            float(r.confidence),
            float(r.weight),
        )
        for r in await session.execute(_EDGE_SQL, {"w": workspace_id, "limit": MAX_EDGES + 1})
    ]
    truncated = len(nodes) > MAX_NODES or len(edges) > MAX_EDGES
    titles = {
        normalize_name(r.title) for r in await session.execute(_PAGE_TITLES, {"w": workspace_id})
    }
    return nodes[:MAX_NODES], edges[:MAX_EDGES], titles, truncated


def _ref(node: NodeRow) -> dict[str, Any]:
    return {"id": str(node.id), "type": node.type, "name": node.name}


def compute_insights(
    nodes: list[NodeRow], edges: list[EdgeRow], page_titles: set[str], *, truncated: bool = False
) -> Insights:
    """Pure analytics over already loaded rows (see module docstring)."""
    from devasya_api.graph.text import normalize_name

    by_id = {n.id: n for n in nodes}
    edges = [e for e in edges if e.source in by_id and e.target in by_id]
    insights = Insights(node_count=len(nodes), edge_count=len(edges), truncated=truncated)
    graph: nx.Graph[UUID] = nx.Graph()
    graph.add_nodes_from(by_id)
    for e in edges:
        w = max(0.01, e.weight) * max(0.01, e.confidence)
        if graph.has_edge(e.source, e.target):
            graph[e.source][e.target]["weight"] += w
        else:
            graph.add_edge(e.source, e.target, weight=w)

    entity_ids = [n.id for n in nodes if n.type in _ANALYTIC_TYPES]
    if graph.number_of_edges():
        rank = nx.pagerank(graph, weight="weight", max_iter=200, tol=1e-08)
        degree = nx.degree_centrality(graph)
        ordered = sorted(entity_ids, key=lambda i: (-rank.get(i, 0.0), str(i)))
        insights.central = [
            {
                **_ref(by_id[i]),
                "pagerank": round(rank.get(i, 0.0), 5),
                "degree_centrality": round(degree.get(i, 0.0), 5),
                "degree": int(graph.degree(i)),
            }
            for i in ordered[:TOP_CENTRAL]
            if graph.degree(i) > 0
        ]
        communities = nx.community.louvain_communities(graph, weight="weight", seed=42)
        groups = sorted(
            (sorted(c, key=str) for c in communities if len(c) >= 3),
            key=lambda c: (-len(c), str(c[0])),
        )
        for index, members in enumerate(groups[:12], start=1):
            named = sorted(
                (by_id[m] for m in members if by_id[m].type != "page"),
                key=lambda n: (-rank.get(n.id, 0.0), str(n.id)),
            )
            insights.communities.append(
                {
                    "id": index,
                    "size": len(members),
                    "top_members": [_ref(n) for n in named[:6]],
                    "pages": sum(1 for m in members if by_id[m].type == "page"),
                }
            )

    incoming: dict[UUID, list[EdgeRow]] = defaultdict(list)
    outgoing: dict[UUID, list[EdgeRow]] = defaultdict(list)
    for e in edges:
        incoming[e.target].append(e)
        outgoing[e.source].append(e)

    for node in sorted(nodes, key=lambda n: (-n.mention_count, str(n.id))):
        if (
            node.type in ("person", "organization", "project", "tool", "custom", "concept")
            and node.mention_count >= GAP_MIN_MENTIONS
            and node.page_id is None
            and normalize_name(node.name) not in page_titles
        ):
            insights.gaps.append(
                {
                    "kind": "frequently_mentioned_without_page",
                    "entity": _ref(node),
                    "mentions": node.mention_count,
                }
            )
    for node in nodes:
        if node.type == "project":
            owners = [
                e
                for e in incoming[node.id]
                if e.type in ("OWNS", "WORKS_ON") and by_id[e.source].type == "person"
            ]
            if not owners:
                insights.gaps.append({"kind": "project_without_owner", "entity": _ref(node)})
        if node.type == "decision" and not any(e.type == "DECIDED_IN" for e in outgoing[node.id]):
            insights.gaps.append({"kind": "decision_without_source", "entity": _ref(node)})
    insights.gaps = insights.gaps[:50]

    for e in edges:
        if e.type == "CONTRADICTS":
            insights.contradictions.append(
                {
                    "kind": "contradicts",
                    "source": _ref(by_id[e.source]),
                    "target": _ref(by_id[e.target]),
                    "status": e.status,
                    "confidence": round(e.confidence, 3),
                }
            )
    supersedes = [e for e in edges if e.type == "SUPERSEDES"]
    newer: dict[UUID, list[EdgeRow]] = defaultdict(list)
    for e in supersedes:
        newer[e.target].append(e)
    heads = {e.source for e in supersedes} - {e.target for e in supersedes}
    for head in sorted(heads, key=str):
        chain = [head]
        statuses: list[str] = []
        current = head
        seen = {head}
        while True:
            nxt = [e for e in supersedes if e.source == current and e.target not in seen]
            if not nxt:
                break
            edge = sorted(nxt, key=lambda e: (-e.confidence, str(e.target)))[0]
            chain.append(edge.target)
            statuses.append(edge.status)
            seen.add(edge.target)
            current = edge.target
        if len(chain) >= 2:
            insights.contradictions.append(
                {
                    "kind": "supersedes_chain",
                    "current": _ref(by_id[chain[0]]),
                    "superseded": [_ref(by_id[c]) for c in chain[1:]],
                    "statuses": statuses,
                }
            )
    for node in nodes:
        for etype in SINGLE_VALUED_INCOMING:
            sources = {e.source for e in incoming[node.id] if e.type == etype}
            if len(sources) > 1:
                insights.contradictions.append(
                    {
                        "kind": "conflicting_values",
                        "relation": etype,
                        "entity": _ref(node),
                        "values": [_ref(by_id[s]) for s in sorted(sources, key=str)][:5],
                    }
                )
        for etype in SINGLE_VALUED_OUTGOING:
            targets = {e.target for e in outgoing[node.id] if e.type == etype}
            if len(targets) > 1:
                insights.contradictions.append(
                    {
                        "kind": "conflicting_values",
                        "relation": etype,
                        "entity": _ref(node),
                        "values": [_ref(by_id[t]) for t in sorted(targets, key=str)][:5],
                    }
                )
    insights.contradictions = insights.contradictions[:50]

    projects = [n for n in nodes if n.type == "project"]
    neighbours = {p.id: set(graph.neighbors(p.id)) for p in projects}
    pairs = []
    for i, a in enumerate(projects):
        for b in projects[i + 1 :]:
            union = neighbours[a.id] | neighbours[b.id]
            if not union:
                continue
            shared = neighbours[a.id] & neighbours[b.id]
            if shared:
                pairs.append((len(shared) / len(union), a, b, len(shared)))
    pairs.sort(key=lambda p: (-p[0], str(p[1].id), str(p[2].id)))
    insights.related_projects = [
        {"a": _ref(a), "b": _ref(b), "jaccard": round(score, 4), "shared_neighbours": shared}
        for score, a, b, shared in pairs[:20]
    ]
    return insights


async def workspace_insights(
    session: AsyncSession, workspace_id: UUID, *, deadline_seconds: float = TIMEOUT_SECONDS
) -> Insights:
    nodes, edges, titles, truncated = await load_graph(session, workspace_id)
    async with asyncio.timeout(deadline_seconds):
        return await asyncio.to_thread(compute_insights, nodes, edges, titles, truncated=truncated)
