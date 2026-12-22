"""GraphRAG retrieval: entity linking, bounded traversal, evidence blocks (``devasya_app``).

1. Entity linking: active nodes whose normalized name (or alias) occurs in the question,
   found with ``pg_trgm`` word similarity (``normalized_name <% question``) and exact n-gram
   matches; at most ``MAX_SEEDS`` seeds.
2. Traversal: breadth first over ``inferred``/``confirmed`` edges (``MENTIONS`` excluded:
   co-occurrence is covered by node evidence), depth <= ``GRAPH_MAX_DEPTH``, at most
   ``GRAPH_MAX_NODES`` nodes, with ``statement_timeout = GRAPH_QUERY_TIMEOUT_MS`` set for
   the transaction and an overall ``asyncio`` deadline. Every statement filters by the
   workspace in addition to RLS (members only).
3. Facts: each traversed edge with its status (``inferred`` / ``confirmed``) and confidence.
   A path score is the product of edge confidences times ``DECAY`` per hop.
4. Evidence: the ``kg_evidence`` blocks of the facts (and of the linked entities), mapped to
   current, non-archived blocks, scored by path score x evidence confidence. These blocks are
   citable sources; the facts themselves never are.

No question text, names or block text are logged.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.core.config import Settings
from devasya_api.core.errors import AppError
from devasya_api.graph.text import normalize_name, tokens
from devasya_api.retrieval import sql as retrieval_sql
from devasya_api.retrieval.types import RetrievedBlock

logger = logging.getLogger("devasya_api.graph.retrieval")

MAX_SEEDS = 6
MAX_FACTS = 40
MAX_EVIDENCE = 20
DECAY = 0.85
NODE_EVIDENCE_FACTOR = 0.8
_UUID_ARRAY = ARRAY(PG_UUID(as_uuid=True))
_STOP = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "at",
        "for",
        "by",
        "with",
        "from",
        "as",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "it",
        "its",
        "this",
        "that",
        "what",
        "which",
        "who",
        "whom",
        "whose",
        "when",
        "where",
        "why",
        "how",
        "do",
        "does",
        "did",
        "has",
        "have",
        "had",
        "can",
        "could",
        "should",
        "would",
        "will",
        "about",
        "our",
        "we",
        "you",
        "your",
        "their",
        "there",
        "any",
        "all",
    ]
)


class GraphQueryTimeoutError(AppError):
    code = "graph_timeout"
    status_code = 504

    def __init__(self) -> None:
        super().__init__("The graph query took too long.")


@dataclass(frozen=True, slots=True)
class LinkedEntity:
    id: UUID
    type: str
    name: str
    score: float
    mention_count: int


@dataclass(frozen=True, slots=True)
class GraphFact:
    edge_id: UUID
    source_id: UUID
    source: str
    source_type: str
    type: str
    target_id: UUID
    target: str
    target_type: str
    status: str
    confidence: float
    depth: int
    score: float


@dataclass(frozen=True, slots=True)
class GraphEvidence:
    block: RetrievedBlock
    score: float
    rank: int
    via: str  # human-readable path, e.g. "Nordcell -SUPERSEDES-> VoltCore"
    fact_status: str | None  # status of the fact that led here (None: entity mention)


@dataclass
class GraphRetrievalResult:
    entities: list[LinkedEntity] = field(default_factory=list)
    facts: list[GraphFact] = field(default_factory=list)
    evidence: list[GraphEvidence] = field(default_factory=list)
    nodes_visited: int = 0
    depth: int = 0
    truncated: bool = False
    timings_ms: dict[str, float] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not self.entities


def question_grams(question: str, max_n: int = 4) -> list[str]:
    words = tokens(question)
    grams: set[str] = set()
    for n in range(1, max_n + 1):
        for i in range(len(words) - n + 1):
            gram = words[i : i + n]
            if n == 1 and (gram[0] in _STOP or len(gram[0]) < 3):
                continue
            if gram[0] in _STOP or gram[-1] in _STOP:
                continue
            grams.add(" ".join(gram))
    return sorted(grams)[:200]


def accept_link(norm_name: str, question_norm: str, similarity: float, exact: bool) -> float:
    """Score a candidate seed (0 = reject). Names must really occur in the question."""
    if exact:
        return 1.0
    name_tokens = [t for t in norm_name.split() if t not in _STOP]
    q_tokens = set(question_norm.split())
    if not name_tokens:
        return 0.0
    covered = sum(1 for t in name_tokens if t in q_tokens) / len(name_tokens)
    if len(name_tokens) > 5:  # long names (decisions, tasks) need a close phrase match
        return similarity if similarity >= 0.75 and covered >= 0.6 else 0.0
    if covered == 1.0:
        return max(similarity, 0.9)
    return similarity if similarity >= 0.8 else 0.0


def path_score(parent: float, confidence: float) -> float:
    return parent * max(0.05, min(1.0, confidence)) * DECAY


_LINK = text(
    """
    SELECT id, type, name, normalized_name, mention_count,
           word_similarity(normalized_name, :q) AS sim,
           (normalized_name = ANY(:grams)
            OR coalesce(properties->'alias_keys', '[]'::jsonb) ?| :grams) AS exact
    FROM kg_nodes
    WHERE workspace_id = :w AND status = 'active' AND type <> 'page'
      AND length(normalized_name) >= 3
      AND (normalized_name <% :q OR normalized_name = ANY(:grams)
           OR coalesce(properties->'alias_keys', '[]'::jsonb) ?| :grams)
    ORDER BY exact DESC, sim DESC, mention_count DESC, id
    LIMIT 40
    """
)
_EDGES = text(
    """
    SELECT id, source_node_id, target_node_id, type, status, confidence
    FROM kg_edges
    WHERE workspace_id = :w AND status = ANY(:statuses) AND type <> 'MENTIONS'
      AND (source_node_id = ANY(:frontier) OR target_node_id = ANY(:frontier))
    ORDER BY confidence DESC, id
    LIMIT :limit
    """
).bindparams(bindparam("frontier", type_=_UUID_ARRAY))
_NODES = text(
    """
    SELECT id, type, name FROM kg_nodes
    WHERE workspace_id = :w AND status = 'active' AND id = ANY(:ids)
    """
).bindparams(bindparam("ids", type_=_UUID_ARRAY))
_EVIDENCE = text(
    """
    SELECT ev.node_id, ev.edge_id, ev.page_id, ev.source_block_id, ev.confidence
    FROM kg_evidence ev
    JOIN pages p ON p.id = ev.page_id AND p.workspace_id = ev.workspace_id
    WHERE ev.workspace_id = :w AND p.archived_at IS NULL AND ev.source_block_id IS NOT NULL
      AND (ev.edge_id = ANY(:edges) OR ev.node_id = ANY(:nodes))
    ORDER BY ev.confidence DESC, ev.id
    LIMIT 600
    """
).bindparams(bindparam("edges", type_=_UUID_ARRAY), bindparam("nodes", type_=_UUID_ARRAY))
_BLOCK_IDS = text(
    """
    SELECT b.id, b.page_id, b.source_block_id FROM blocks b
    JOIN unnest(CAST(:pages AS uuid[]), CAST(:sids AS text[])) AS k(page_id, sid)
      ON b.page_id = k.page_id AND b.source_block_id = k.sid
    WHERE b.workspace_id = :w
    """
)
_SET_TIMEOUT = text("SELECT set_config('statement_timeout', :v, true)")
_GET_TIMEOUT = text("SELECT current_setting('statement_timeout')")


async def graph_retrieve(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    question: str,
    settings: Settings,
    depth: int | None = None,
    limit: int | None = None,
    max_evidence: int = MAX_EVIDENCE,
    statuses: tuple[str, ...] = ("inferred", "confirmed"),
) -> GraphRetrievalResult:
    """Graph context for ``question`` (caller checked membership; RLS applies anyway)."""
    depth = max(1, min(depth or settings.graph_max_depth, settings.graph_max_depth))
    max_nodes = max(1, min(limit or settings.graph_max_nodes, settings.graph_max_nodes))
    previous = (await session.execute(_GET_TIMEOUT)).scalar_one()
    await session.execute(_SET_TIMEOUT, {"v": str(int(settings.graph_query_timeout_ms))})
    started = time.perf_counter()
    try:
        async with asyncio.timeout(settings.graph_query_timeout_ms / 1000 * 3):
            result = await _retrieve(
                session, workspace_id, question, depth, max_nodes, max_evidence, statuses
            )
    except TimeoutError:
        raise GraphQueryTimeoutError from None
    except Exception as exc:
        if "statement timeout" in str(getattr(exc, "orig", exc)).lower() or (
            "QueryCanceled" in type(getattr(exc, "orig", exc)).__name__
        ):
            raise GraphQueryTimeoutError from None
        raise
    await session.execute(_SET_TIMEOUT, {"v": str(previous)})
    result.timings_ms["total"] = round((time.perf_counter() - started) * 1000, 2)
    logger.info(
        "graph retrieval completed",
        extra={
            "workspace_id": str(workspace_id),
            "seeds": len(result.entities),
            "facts": len(result.facts),
            "evidence": len(result.evidence),
            "nodes": result.nodes_visited,
            "truncated": result.truncated,
            "graph_ms": result.timings_ms["total"],
        },
    )
    return result


async def link_entities(
    session: AsyncSession, workspace_id: UUID, question: str
) -> list[LinkedEntity]:
    qnorm = normalize_name(question)
    if not qnorm:
        return []
    grams = question_grams(question)
    rows = await session.execute(_LINK, {"w": workspace_id, "q": qnorm, "grams": grams or [""]})
    out: list[LinkedEntity] = []
    for r in rows:
        score = accept_link(r.normalized_name, qnorm, float(r.sim or 0.0), bool(r.exact))
        if score > 0:
            out.append(LinkedEntity(r.id, r.type, r.name, round(score, 4), int(r.mention_count)))
    out.sort(key=lambda e: (-e.score, -e.mention_count, str(e.id)))
    # A name contained in a longer linked name of the same type is redundant.
    chosen: list[LinkedEntity] = []
    for entity in out:
        if any(
            c.type == entity.type
            and re.search(rf"\b{re.escape(entity.name.lower())}\b", c.name.lower())
            for c in chosen
        ):
            continue
        chosen.append(entity)
        if len(chosen) >= MAX_SEEDS:
            break
    return chosen


async def _retrieve(
    session: AsyncSession,
    workspace_id: UUID,
    question: str,
    depth: int,
    max_nodes: int,
    max_evidence: int,
    statuses: tuple[str, ...],
) -> GraphRetrievalResult:
    t = time.perf_counter()
    result = GraphRetrievalResult(depth=depth)
    result.entities = await link_entities(session, workspace_id, question)
    result.timings_ms["link"] = round((time.perf_counter() - t) * 1000, 2)
    if not result.entities:
        return result
    t = time.perf_counter()
    nodes: dict[UUID, tuple[str, str]] = {e.id: (e.type, e.name) for e in result.entities}
    score: dict[UUID, float] = {e.id: e.score for e in result.entities}
    via: dict[UUID, str] = {e.id: e.name for e in result.entities}
    facts: dict[UUID, GraphFact] = {}
    frontier = [e.id for e in result.entities]
    for hop in range(1, depth + 1):
        if not frontier:
            break
        rows = (
            await session.execute(
                _EDGES,
                {
                    "w": workspace_id,
                    "statuses": list(statuses),
                    "frontier": frontier,
                    "limit": max_nodes * 4,
                },
            )
        ).all()
        if len(rows) >= max_nodes * 4:
            result.truncated = True
        unknown = {n for r in rows for n in (r.source_node_id, r.target_node_id) if n not in nodes}
        if unknown:
            for n in await session.execute(_NODES, {"w": workspace_id, "ids": sorted(unknown)}):
                nodes[n.id] = (n.type, n.name)
        next_frontier: list[UUID] = []
        frontier_set = set(frontier)
        for r in rows:
            src, dst = r.source_node_id, r.target_node_id
            if src not in nodes or dst not in nodes:
                continue  # touches a merged/deleted node
            here = src if src in frontier_set else dst
            other = dst if here == src else src
            base = score.get(here, 0.0)
            value = path_score(base, float(r.confidence))
            if r.id not in facts or facts[r.id].score < value:
                facts[r.id] = GraphFact(
                    edge_id=r.id,
                    source_id=src,
                    source=nodes[src][1],
                    source_type=nodes[src][0],
                    type=r.type,
                    target_id=dst,
                    target=nodes[dst][1],
                    target_type=nodes[dst][0],
                    status=r.status,
                    confidence=round(float(r.confidence), 4),
                    depth=hop,
                    score=round(value, 6),
                )
            if other not in score:
                if len(score) >= max_nodes:
                    result.truncated = True
                    continue
                score[other] = value
                arrow = f"-{r.type}->" if here == src else f"<-{r.type}-"
                via[other] = f"{via.get(here, nodes[here][1])} {arrow} {nodes[other][1]}"
                next_frontier.append(other)
        frontier = next_frontier
    result.nodes_visited = len(score)
    ordered = sorted(facts.values(), key=lambda f: (-f.score, str(f.edge_id)))
    result.facts = ordered[:MAX_FACTS]
    result.timings_ms["traverse"] = round((time.perf_counter() - t) * 1000, 2)
    t = time.perf_counter()
    result.evidence = await _evidence(
        session, workspace_id, result, score, via, facts, max_evidence
    )
    result.timings_ms["evidence"] = round((time.perf_counter() - t) * 1000, 2)
    return result


async def _evidence(
    session: AsyncSession,
    workspace_id: UUID,
    result: GraphRetrievalResult,
    node_score: dict[UUID, float],
    via: dict[UUID, str],
    facts: dict[UUID, GraphFact],
    max_evidence: int,
) -> list[GraphEvidence]:
    fact_list = list(facts.values())[: MAX_FACTS * 2]
    # Node evidence only for the linked entities and their direct neighbours.
    close = [n for n, s in node_score.items() if n in {e.id for e in result.entities}]
    close += [
        f.target_id if f.source_id in close else f.source_id for f in fact_list if f.depth == 1
    ]
    rows = (
        await session.execute(
            _EVIDENCE,
            {
                "w": workspace_id,
                "edges": [f.edge_id for f in fact_list] or [UUID(int=0)],
                "nodes": sorted(set(close), key=str) or [UUID(int=0)],
            },
        )
    ).all()
    best: dict[tuple[UUID, str], tuple[float, str, str | None]] = {}
    for r in rows:
        if r.edge_id is not None and r.edge_id in facts:
            fact = facts[r.edge_id]
            value = fact.score * float(r.confidence)
            label = f"{fact.source} -{fact.type}-> {fact.target}"
            status: str | None = fact.status
        elif r.node_id is not None and r.node_id in node_score:
            value = node_score[r.node_id] * float(r.confidence) * NODE_EVIDENCE_FACTOR
            label = via.get(r.node_id, "")
            status = None
        else:
            continue
        key = (r.page_id, str(r.source_block_id))
        if key not in best or best[key][0] < value:
            best[key] = (value, label, status)
    ranked = sorted(best.items(), key=lambda kv: (-kv[1][0], str(kv[0][0]), kv[0][1]))
    ranked = ranked[: max_evidence * 2]
    if not ranked:
        return []
    id_rows = await session.execute(
        _BLOCK_IDS,
        {
            "w": workspace_id,
            "pages": [k[0] for k, _ in ranked],
            "sids": [k[1] for k, _ in ranked],
        },
    )
    block_ids = {(r.page_id, r.source_block_id): r.id for r in id_rows}
    wanted = [block_ids[k] for k, _ in ranked if k in block_ids]
    if not wanted:
        return []
    fetched = {
        r.block_id: r
        for r in await session.execute(
            retrieval_sql.CANDIDATES, {"workspace_id": workspace_id, "ids": wanted}
        )
    }
    out: list[GraphEvidence] = []
    for key, (value, label, status) in ranked:
        block_id = block_ids.get(key)
        row = fetched.get(block_id) if block_id else None
        if row is None or not row.text:
            continue
        out.append(
            GraphEvidence(
                block=RetrievedBlock(
                    block_id=row.block_id,
                    source_block_id=row.source_block_id,
                    page_id=row.page_id,
                    page_title=row.page_title,
                    heading_path=list(row.heading_path),
                    block_type=row.block_type,
                    text=row.text,
                    source_revision=row.source_revision,
                    lexical_rank=None,
                    semantic_rank=None,
                    rrf_score=round(value, 6),
                    rerank_score=None,
                    rank=len(out) + 1,
                ),
                score=round(value, 6),
                rank=len(out) + 1,
                via=label[:300],
                fact_status=status,
            )
        )
        if len(out) >= max_evidence:
            break
    return out
