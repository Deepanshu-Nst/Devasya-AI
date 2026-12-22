"""Knowledge-graph evaluation on a seeded scratch database (synthetic Lumora corpus).

    uv run python -m devasya_api.evaluation.graph_eval graph    --database devasya_tmp_graph_eval
    uv run python -m devasya_api.evaluation.graph_eval graphrag --database devasya_tmp_graph_eval
    uv run python -m devasya_api.evaluation.graph_eval all      --database ... [--export FILE]

* ``graph`` (report kind ``graph_extraction``): the eval split is seeded and the graph built
  through the real worker code (``graph.store``, two passes, name embeddings with the local
  bi-encoder). Predicted entities/relations per page (nodes and edges with evidence on that
  page) are scored against ``ml/evaluation/datasets/graph-gold/v1`` (precision, recall, F1,
  micro-averaged, per type). Person-extraction recall per name-origin group uses the
  counterfactual helpers of ``devasya_ml.fairness``: the person names of the annotated pages
  are swapped into each group and the (pure, deterministic) extractor runs on every version.
* ``graphrag`` (report kind ``graphrag``): ``ml/evaluation/datasets/graphrag/v1`` questions,
  retrieval level only (no LLM): hybrid vs hybrid + graph, each with and without the
  Cross-Encoder, Recall@5/10, nDCG@10, MRR@10 on answerable questions, paired bootstrap CIs,
  graph traversal latency, and how often unanswerable questions would still be answered.

Reports are written to ``EVAL_REPORTS_DIR/<run_id>/`` and contain metrics and ids only.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from devasya_ml._device import DeviceChoice
from devasya_ml.evaluation.dataset import EvalDataset, default_evaluation_root, load_split
from devasya_ml.evaluation.latency import summarize_latency
from devasya_ml.evaluation.metrics import mean, query_metrics
from devasya_ml.evaluation.report import (
    Comparison,
    DatasetRef,
    EvaluationReport,
    ModelRef,
    ModeReport,
    QueryScore,
    RunConfig,
)
from devasya_ml.evaluation.stats import paired_bootstrap_ci
from sqlalchemy import text

from devasya_api.core.config import Settings, get_settings
from devasya_api.db.rls import set_request_context
from devasya_api.evaluation import models as m
from devasya_api.evaluation.artifacts import make_run_id, write_report
from devasya_api.evaluation.infra import Engines, environment, make_engines
from devasya_api.evaluation.retrieval_eval import eval_settings
from devasya_api.evaluation.seed import SeededWorkspace, index_workspace, seed_pages
from devasya_api.graph.__main__ import rebuild_workspace
from devasya_api.graph.extract import EXTRACTOR_VERSION, extract_page
from devasya_api.graph.retrieval import graph_retrieve
from devasya_api.graph.store import GraphDeps, export_graph
from devasya_api.graph.text import normalize_name, token_set_similarity
from devasya_api.graph.types import BlockInput, PageInput
from devasya_api.knowledge.providers import AsyncReranker
from devasya_api.retrieval import retrieve
from devasya_api.retrieval.graph_fusion import GraphCandidate, fuse_and_rerank

logger = logging.getLogger("devasya_api.evaluation.graph")

TOP_K = 10
FUZZY_TYPES = frozenset({"decision", "task", "event"})
FUZZY_DICE = 0.5
UNSCORED_RELATIONS = frozenset({"MENTIONS", "RELATED_TO"})
UNSCORED_ENTITY_TYPES = frozenset({"page", "topic", "concept"})
GOLD_PATH = Path("datasets/graph-gold/v1/annotations.json")
QUESTIONS_PATH = Path("datasets/graphrag/v1/questions.json")
LIMITATIONS = (
    "In-sample: the heuristic-v1 patterns were written while reading these eval pages, so the "
    "extraction scores are not a held-out estimate. A held-out sanity check on the 13 train-"
    "split pages (no gold) is in details.heldout_train_split.",
    "Synthetic, small data: 16 annotated pages and 34 questions over one fictional company. "
    "Differences of a few points are within noise (see the bootstrap intervals).",
    "The gold annotations and questions were written by the same team that wrote the "
    "extractor, from the pages; absolute numbers are optimistic for real workspaces.",
    "The extractor is a deterministic pattern extractor (heuristic-v1); the optional LLM "
    "relation extraction was not evaluated (no external LLM calls in this run).",
    "Retrieval level only: whether an answer generated from the fused evidence is better was "
    "not measured here.",
    "The eval corpus is flat (no parent pages, no inline page links), so structural "
    "BELONGS_TO/link edges are barely exercised here; they are covered by integration tests.",
)


# ------------------------------------------------------------------ data
def evaluation_root() -> Path:
    return default_evaluation_root()


def load_gold(root: Path | None = None) -> dict[str, Any]:
    path = (root or evaluation_root()) / GOLD_PATH
    data: dict[str, Any] = json.loads(path.read_text())
    data["_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return data


def load_questions(root: Path | None = None) -> dict[str, Any]:
    path = (root or evaluation_root()) / QUESTIONS_PATH
    data: dict[str, Any] = json.loads(path.read_text())
    data["_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return data


def validate_datasets(
    dataset: EvalDataset, gold: Mapping[str, Any], questions: Mapping[str, Any]
) -> list[str]:
    """Problems (unknown pages/blocks, dangling relation endpoints, too few items)."""
    problems: list[str] = []
    pages = {p.key for p in dataset.pages}
    blocks = set(dataset.block_index())
    if len(gold["pages"]) < 10:
        problems.append("gold: fewer than 10 annotated pages")
    for page in gold["pages"]:
        if page["page"] not in pages:
            problems.append(f"gold: unknown page {page['page']}")
        names = {e["name"] for e in page["entities"]}
        for rel in page["relations"]:
            for end in (rel["source"], rel["target"]):
                if end.startswith("@page"):
                    key = end.partition(":")[2]
                    if key and key not in pages:
                        problems.append(f"gold: unknown page reference {end}")
                elif end not in names:
                    problems.append(f"gold: {page['page']}: relation endpoint not an entity")
    qs = questions["questions"]
    if len(qs) < 30 or sum(1 for q in qs if q["type"] == "unanswerable") < 5:
        problems.append("questions: need >= 30 questions and >= 5 unanswerable")
    for q in qs:
        for key in q["relevant"]:
            if key not in blocks:
                problems.append(f"questions: {q['id']}: unknown block {key}")
        if (q["type"] == "unanswerable") != (not q["relevant"]):
            problems.append(f"questions: {q['id']}: unanswerable iff no relevant blocks")
    return problems


# ------------------------------------------------------------------ context
@dataclass
class GraphEvalContext:
    settings: Settings
    engines: Engines
    dataset: EvalDataset
    seeded: SeededWorkspace
    embedder: m.Loaded
    reranker: AsyncReranker
    reranker_ref: ModelRef
    seed: int
    build: dict[str, Any] = field(default_factory=dict)
    load_seconds: dict[str, float] = field(default_factory=dict)


async def prepare(database: str, *, device: DeviceChoice, seed: int) -> GraphEvalContext:
    settings = eval_settings()
    engines = make_engines(settings, database)
    dataset = load_split("eval")
    seeded = await seed_pages(engines, list(dataset.pages), label="graph-eval:workspace-eval")
    loaded = m.make_embedder(m.EMBEDDING_SPECS["bge-small"], device=device)
    started = time.perf_counter()
    await loaded.embedder.load()
    load = {"embedding:bge-small": time.perf_counter() - started}
    await index_workspace(engines, loaded.embedder, settings, seeded)
    reranker, inner = m.make_reranker(m.RERANKER_SPECS["minilm-l6"], device=device)
    started = time.perf_counter()
    await reranker.load()
    load["reranker:minilm-l6"] = time.perf_counter() - started
    started = time.perf_counter()
    build = await rebuild_workspace(
        engines.worker_sessions(),
        settings,
        seeded.workspace_id,
        deps=GraphDeps(embedder=loaded.embedder),
    )
    build["seconds"] = round(time.perf_counter() - started, 2)
    logger.info("graph built: %s nodes, %s edges", build["nodes"], build["edges"])
    ref = m.reranker_ref(m.RERANKER_SPECS["minilm-l6"], inner, "reranker")
    return GraphEvalContext(
        settings, engines, dataset, seeded, loaded, reranker, ref, seed, build, load
    )


def _base_config(ctx: GraphEvalContext, notes: dict[str, str]) -> RunConfig:
    s = ctx.settings
    return RunConfig(
        seed=ctx.seed,
        top_k=TOP_K,
        lexical_candidates=s.retrieval_lexical_candidates,
        semantic_candidates=s.retrieval_semantic_candidates,
        rrf_k=s.retrieval_rrf_k,
        rerank_candidates=s.retrieval_rerank_candidates,
        models=(m.embedding_ref(ctx.embedder), ctx.reranker_ref),
        notes={
            **notes,
            "database": ctx.engines.database,
            "extractor": EXTRACTOR_VERSION,
            "graph_max_depth": str(s.graph_max_depth),
            "graph_max_nodes": str(s.graph_max_nodes),
            "graph_auto_merge_threshold": str(s.graph_auto_merge_threshold),
            "graph_candidate_threshold": str(s.graph_candidate_threshold),
            "graph_build": json.dumps({k: v for k, v in ctx.build.items() if k != "workspace_id"}),
            "model_load_seconds": ", ".join(f"{k}={v:.1f}" for k, v in ctx.load_seconds.items()),
        },
    )


# ------------------------------------------------------------------ extraction scoring
@dataclass(frozen=True, slots=True)
class PredEntity:
    ref: str  # node id, or "page:<uuid>" for page nodes
    type: str
    name: str


def _etype(node_type: str, custom_type: str | None) -> str:
    return custom_type if node_type == "custom" and custom_type else node_type


def entity_matches(gold_type: str, gold_name: str, pred: PredEntity) -> bool:
    if gold_type != pred.type:
        return False
    if gold_type in FUZZY_TYPES:
        return token_set_similarity(gold_name, pred.name) >= FUZZY_DICE
    return normalize_name(gold_name, gold_type) == normalize_name(pred.name, pred.type)


def match_entities(
    gold: Sequence[Mapping[str, str]], preds: Sequence[PredEntity]
) -> dict[str, PredEntity]:
    """Greedy one-to-one matching (best word overlap first). gold name -> prediction."""
    pairs: list[tuple[float, int, int]] = []
    for gi, g in enumerate(gold):
        for pi, p in enumerate(preds):
            if entity_matches(g["type"], g["name"], p):
                pairs.append((token_set_similarity(g["name"], p.name), gi, pi))
    pairs.sort(key=lambda t: (-t[0], t[1], t[2]))
    used_g: set[int] = set()
    used_p: set[int] = set()
    out: dict[str, PredEntity] = {}
    for _, gi, pi in pairs:
        if gi in used_g or pi in used_p:
            continue
        used_g.add(gi)
        used_p.add(pi)
        out[gold[gi]["name"]] = preds[pi]
    return out


def prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
    }


def score_page(
    gold_page: Mapping[str, Any],
    preds: Sequence[PredEntity],
    pred_relations: Sequence[tuple[str, str, str]],
    page_refs: Mapping[str, str],
) -> dict[str, Any]:
    """Counts for one page. ``page_refs`` maps "@page" / "@page:<key>" to prediction refs."""
    gold_entities = gold_page["entities"]
    matched = match_entities(gold_entities, preds)
    by_type: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for g in gold_entities:
        by_type[g["type"]][0 if g["name"] in matched else 2] += 1
    matched_refs = {p.ref for p in matched.values()}
    for p in preds:
        if p.ref not in matched_refs:
            by_type[p.type][1] += 1

    def ref(end: str) -> str | None:
        if end.startswith("@page"):
            return page_refs.get(end)
        hit = matched.get(end)
        return hit.ref if hit else None

    gold_rel = set()
    for r in gold_page["relations"]:
        gold_rel.add(
            (
                ref(r["source"]) or f"?{r['source']}",
                r["type"],
                ref(r["target"]) or f"?{r['target']}",
            )
        )
    pred_rel = set(pred_relations)
    rel_by_type: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for item in gold_rel:
        rel_by_type[item[1]][0 if item in pred_rel else 2] += 1
    for item in pred_rel - gold_rel:
        rel_by_type[item[1]][1] += 1
    return {"entities": dict(by_type), "relations": dict(rel_by_type)}


async def _page_predictions(
    ctx: GraphEvalContext, page_id: UUID
) -> tuple[list[PredEntity], list[tuple[str, str, str]]]:
    ws = ctx.seeded.workspace_id
    async with ctx.engines.worker.connect() as conn:
        nodes = (
            await conn.execute(
                text(
                    """
                    SELECT DISTINCT n.id, n.type, n.custom_type, n.name, n.page_id
                    FROM kg_evidence ev JOIN kg_nodes n ON n.id = ev.node_id
                    WHERE ev.workspace_id = :w AND ev.page_id = :p AND n.status = 'active'
                    """
                ),
                {"w": ws, "p": page_id},
            )
        ).all()
        edges = (
            await conn.execute(
                text(
                    """
                    SELECT DISTINCT e.id, e.type, s.id AS sid, s.type AS stype, s.page_id AS spage,
                           t.id AS tid, t.type AS ttype, t.page_id AS tpage
                    FROM kg_evidence ev JOIN kg_edges e ON e.id = ev.edge_id
                    JOIN kg_nodes s ON s.id = e.source_node_id AND s.status = 'active'
                    JOIN kg_nodes t ON t.id = e.target_node_id AND t.status = 'active'
                    WHERE ev.workspace_id = :w AND ev.page_id = :p
                      AND e.status IN ('inferred', 'confirmed')
                    """
                ),
                {"w": ws, "p": page_id},
            )
        ).all()

    def node_ref(node_id: UUID, node_type: str, node_page: UUID | None) -> str:
        return f"page:{node_page}" if node_type == "page" else str(node_id)

    preds = [
        PredEntity(node_ref(r.id, r.type, r.page_id), _etype(r.type, r.custom_type), r.name)
        for r in nodes
        if r.type not in UNSCORED_ENTITY_TYPES
    ]
    relations = [
        (node_ref(r.sid, r.stype, r.spage), r.type, node_ref(r.tid, r.ttype, r.tpage))
        for r in edges
        if r.type not in UNSCORED_RELATIONS
    ]
    return preds, relations


def _sum(rows: Sequence[Mapping[str, list[int]]]) -> dict[str, list[int]]:
    total: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for row in rows:
        for key, (tp, fp, fn) in row.items():
            total[key][0] += tp
            total[key][1] += fp
            total[key][2] += fn
    return dict(total)


def heldout_counts() -> dict[str, Any]:
    """Pure-extractor predictions on the train split (pages not used to write the patterns):
    counts by type only (there is no gold for these pages)."""
    train = load_split("train")
    titles = {UUID(int=i + 1): p.title for i, p in enumerate(train.pages)}
    by_type: dict[str, int] = defaultdict(int)
    for i, page in enumerate(train.pages):
        out = extract_page(
            PageInput(
                page_id=UUID(int=i + 1),
                title=page.title,
                blocks=tuple(
                    BlockInput(b.key, b.block_type, b.text, b.heading_path, {}, b.depth)
                    for b in page.blocks
                ),
                page_titles=titles,
            )
        )
        for key, entity in out.entities.items():
            if key[0] not in ("page", "page_ref"):
                by_type[_etype(entity.type, entity.custom_type)] += 1
    return {"pages": len(train.pages), "predicted_entities_by_type": dict(sorted(by_type.items()))}


def fairness_person_recall(dataset: EvalDataset, gold: Mapping[str, Any]) -> dict[str, Any]:
    """Person recall of the pure extractor per name-origin group (counterfactual names)."""
    from devasya_ml.fairness import GROUPS, counterfactual_names, counterfactual_texts, group_gaps

    pages = {p.key: p for p in dataset.pages}
    titles = {UUID(int=i + 1): p.title for i, p in enumerate(dataset.pages)}
    by_title = {t: pid for pid, t in titles.items()}
    per_group: dict[str, dict[str, float]] = {}
    counts: dict[str, dict[str, int]] = {}
    original_hits = 0
    original_total = 0
    for group in ("original", *GROUPS):
        found = total = 0
        for gp in gold["pages"]:
            people = [e["name"] for e in gp["entities"] if e["type"] == "person"]
            if not people:
                continue
            page = pages[gp["page"]]
            if group == "original":
                swapped_people = people
                texts = {b.key: b.text for b in page.blocks}
            else:
                swapped_people = counterfactual_names(people)[group]
                texts = {b.key: counterfactual_texts(b.text, people)[group] for b in page.blocks}
            page_input = PageInput(
                page_id=by_title[page.title],
                title=page.title,
                blocks=tuple(
                    BlockInput(b.key, b.block_type, texts[b.key], b.heading_path, {}, b.depth)
                    for b in page.blocks
                ),
                page_titles=titles,
            )
            out = extract_page(page_input)
            predicted = {
                normalize_name(e.name, "person")
                for e in out.entities.values()
                if e.type == "person"
            }
            for name in swapped_people:
                total += 1
                found += normalize_name(name, "person") in predicted
        per_group[group] = {"person_recall": round(found / total, 4) if total else 0.0}
        counts[group] = {"found": found, "total": total}
        if group == "original":
            original_hits, original_total = found, total
    groups_only = {g: v for g, v in per_group.items() if g != "original"}
    return {
        "method": (
            "devasya_ml.fairness counterfactual_texts: the person names of the annotated pages "
            "are replaced by synthetic names of each group (everything else identical), the "
            "deterministic extractor runs on every version; recall of the substituted names."
        ),
        "per_group": per_group,
        "counts": counts,
        "max_gap": group_gaps(groups_only),
        "original_recall": round(original_hits / original_total, 4) if original_total else 0.0,
    }


async def extraction_report(ctx: GraphEvalContext) -> EvaluationReport:
    gold = load_gold()
    page_ids = ctx.seeded.page_ids
    page_rows = []
    for gp in gold["pages"]:
        pid = page_ids[gp["page"]]
        preds, pred_relations = await _page_predictions(ctx, pid)
        refs = {"@page": f"page:{pid}"}
        for rel in gp["relations"]:
            for end in (rel["source"], rel["target"]):
                if end.startswith("@page:"):
                    refs[end] = f"page:{page_ids[end.partition(':')[2]]}"
        page_rows.append(score_page(gp, preds, pred_relations, refs))
    entities = _sum([r["entities"] for r in page_rows])
    relations = _sum([r["relations"] for r in page_rows])
    ent_total = prf(*(sum(v[i] for v in entities.values()) for i in range(3)))
    rel_total = prf(*(sum(v[i] for v in relations.values()) for i in range(3)))
    fairness = fairness_person_recall(ctx.dataset, gold)
    env = environment()
    summary: dict[str, float | str] = {
        "entity_precision": ent_total["precision"],
        "entity_recall": ent_total["recall"],
        "entity_f1": ent_total["f1"],
        "relation_precision": rel_total["precision"],
        "relation_recall": rel_total["recall"],
        "relation_f1": rel_total["f1"],
        "person_recall_max_group_gap": fairness["max_gap"].get("person_recall", 0.0),
        "extractor": EXTRACTOR_VERSION,
    }
    conclusions = (
        f"Entities: P {ent_total['precision']:.3f} R {ent_total['recall']:.3f} "
        f"F1 {ent_total['f1']:.3f}; relations: P {rel_total['precision']:.3f} "
        f"R {rel_total['recall']:.3f} F1 {rel_total['f1']:.3f} (micro, {len(page_rows)} pages).",
        "Person recall per name-origin group: "
        + ", ".join(f"{g} {v['person_recall']:.2f}" for g, v in fairness["per_group"].items())
        + f"; max gap {summary['person_recall_max_group_gap']}.",
    )
    return EvaluationReport(
        run_id=make_run_id("graph_extraction", env.git_sha),
        kind="graph_extraction",
        created_at=datetime.now(UTC),
        title="Knowledge-graph extraction vs gold annotations (heuristic-v1)",
        dataset=DatasetRef(
            name=gold["name"],
            version=gold["version"],
            split="eval",
            content_sha256=gold["_sha256"],
            num_queries=len(gold["pages"]),
            num_pages=len(gold["pages"]),
            num_blocks=sum(
                len(p.blocks)
                for p in ctx.dataset.pages
                if p.key in {g["page"] for g in gold["pages"]}
            ),
        ),
        config=_base_config(
            ctx,
            {
                "entity_matching": (
                    "same type; normalized name, or word Dice >= 0.5 for decision/task/event"
                ),
                "unscored": "relations MENTIONS, RELATED_TO; entity types page, topic, concept",
            },
        ),
        environment=env,
        summary=summary,
        conclusions=conclusions,
        limitations=LIMITATIONS,
        details={
            "entities": {
                "overall": ent_total,
                "by_type": {k: prf(*v) for k, v in sorted(entities.items())},
            },
            "relations": {
                "overall": rel_total,
                "by_type": {k: prf(*v) for k, v in sorted(relations.items())},
            },
            "per_page": [
                {
                    "page": gp["page"],
                    "entities": prf(
                        *(sum(v[i] for v in row["entities"].values()) for i in range(3))
                    ),
                    "relations": prf(
                        *(sum(v[i] for v in row["relations"].values()) for i in range(3))
                    ),
                }
                for gp, row in zip(gold["pages"], page_rows, strict=True)
            ],
            "fairness_person_recall": fairness,
            "heldout_train_split": heldout_counts(),
            "graph_build": {k: v for k, v in ctx.build.items() if k != "workspace_id"},
        },
    )


# ------------------------------------------------------------------ GraphRAG
SYSTEMS = (
    ("hybrid", "hybrid RRF (lexical + bge-small), no reranker", False, False, "rerank"),
    ("hybrid+graph", "hybrid fused with graph evidence by RRF, no reranker", False, True, "rerank"),
    ("hybrid+rerank", "hybrid, top 30 reranked by ms-marco MiniLM-L6", True, False, "rerank"),
    (
        "hybrid+rerank+graph",
        "hybrid + graph evidence (RRF), then the same reranker orders the candidates",
        True,
        True,
        "rerank",
    ),
    (
        "hybrid+rerank+graph[rrf-final]",
        "as hybrid+rerank+graph, then reranked order and graph order fused again by RRF",
        True,
        True,
        "rrf",
    ),
)


@dataclass
class QuestionRun:
    qid: str
    qtype: str
    ranking: list[str]
    latency_ms: float
    graph_ms: float | None
    top_score: float | None
    graph_evidence: int
    seeds: int


async def _run_question(
    ctx: GraphEvalContext, question: str, *, rerank: bool, graph: bool, final: str = "rerank"
) -> tuple[list[str], float, float | None, float | None, int, int]:
    sessions = ctx.engines.app_sessions()
    reranker = ctx.reranker if rerank else None
    started = time.perf_counter()
    async with sessions() as session, session.begin():
        await set_request_context(session, ctx.seeded.user_id)
        hybrid = await retrieve(
            session,
            user_id=ctx.seeded.user_id,
            workspace_id=ctx.seeded.workspace_id,
            query=question,
            top_k=TOP_K,
            mode="hybrid",
            rerank=rerank,
            embedder=ctx.embedder.embedder,
            reranker=reranker,
            settings=ctx.settings,
        )
    result = hybrid
    graph_ms: float | None = None
    evidence = seeds = 0
    if graph:
        t = time.perf_counter()
        async with sessions() as session, session.begin():
            await set_request_context(session, ctx.seeded.user_id)
            found = await graph_retrieve(
                session,
                workspace_id=ctx.seeded.workspace_id,
                question=question,
                settings=ctx.settings,
            )
        graph_ms = (time.perf_counter() - t) * 1000
        evidence, seeds = len(found.evidence), len(found.entities)
        if found.evidence:
            result, _ = await fuse_and_rerank(
                question,
                hybrid,
                [GraphCandidate(e.block, e.via, e.fact_status) for e in found.evidence],
                reranker=reranker,
                top_k=TOP_K,
                rrf_k=ctx.settings.retrieval_rrf_k,
                candidates=ctx.settings.retrieval_rerank_candidates,
                final="rrf" if final == "rrf" else "rerank",
            )
    latency = (time.perf_counter() - started) * 1000
    ranking = [b.source_block_id for b in result.results if b.source_block_id]
    scores = [b.rerank_score for b in result.results if b.rerank_score is not None]
    return ranking, latency, graph_ms, (max(scores) if scores else None), evidence, seeds


async def graphrag_report(ctx: GraphEvalContext) -> EvaluationReport:
    data = load_questions()
    questions = data["questions"]
    runs: dict[str, list[QuestionRun]] = {}
    # Warm-up (first inference pays one-time costs).
    await _run_question(ctx, questions[0]["question"], rerank=True, graph=True)
    for name, _, rerank, graph, final in SYSTEMS:
        out = []
        for q in questions:
            ranking, latency, graph_ms, top, ev, seeds = await _run_question(
                ctx, q["question"], rerank=rerank, graph=graph, final=final
            )
            out.append(QuestionRun(q["id"], q["type"], ranking, latency, graph_ms, top, ev, seeds))
        runs[name] = out
    answerable = [q for q in questions if q["relevant"]]
    qrels = {q["id"]: q["relevant"] for q in answerable}
    modes: list[ModeReport] = []
    per_query: dict[str, dict[str, dict[str, float]]] = {}
    threshold = ctx.settings.ask_min_rerank_score
    unanswerable_stats: dict[str, dict[str, float]] = {}
    for name, description, rerank, graph, _final in SYSTEMS:
        rows = {r.qid: r for r in runs[name]}
        metrics = {
            q["id"]: query_metrics(rows[q["id"]].ranking, qrels[q["id"]]).as_dict()
            for q in answerable
        }
        per_query[name] = metrics
        by_type: dict[str, dict[str, float]] = {}
        for qtype in sorted({q["type"] for q in answerable}):
            ids = [q["id"] for q in answerable if q["type"] == qtype]
            by_type[qtype] = {
                k: round(mean([metrics[i][k] for i in ids]), 4) for k in metrics[ids[0]]
            }
        overall = {
            k: round(mean([v[k] for v in metrics.values()]), 4)
            for k in next(iter(metrics.values()))
        }
        unans = [rows[q["id"]] for q in questions if not q["relevant"]]
        if rerank:
            would_answer = mean([float((r.top_score or -1e9) >= threshold) for r in unans])
            unanswerable_stats[name] = {
                "would_answer_rate": round(would_answer, 4),
                "answerable_kept_rate": round(
                    mean(
                        [float((rows[q["id"]].top_score or -1e9) >= threshold) for q in answerable]
                    ),
                    4,
                ),
            }
        candidates: dict[str, float] = {}
        if graph:
            gms = [r.graph_ms for r in runs[name] if r.graph_ms is not None]
            g = summarize_latency(gms)
            candidates = {
                "graph_p50_ms": round(g.p50_ms, 2),
                "graph_p95_ms": round(g.p95_ms, 2),
                "graph_evidence_mean": round(
                    mean([float(r.graph_evidence) for r in runs[name]]), 2
                ),
                "linked_seeds_mean": round(mean([float(r.seeds) for r in runs[name]]), 2),
                "questions_with_graph_evidence": float(
                    sum(1 for r in runs[name] if r.graph_evidence)
                ),
                "unanswerable_with_graph_evidence": float(
                    sum(1 for r in unans if r.graph_evidence)
                ),
            }
        modes.append(
            ModeReport(
                name=name,
                description=description,
                scored_queries=len(answerable),
                overall=overall,
                by_type=by_type,
                latency=summarize_latency([r.latency_ms for r in runs[name]]),
                candidates=candidates,
                per_query=tuple(
                    QueryScore(query_id=q["id"], type=q["type"], metrics=metrics[q["id"]])
                    for q in answerable
                ),
            )
        )
    comparisons: list[Comparison] = []
    for base, cand in (
        ("hybrid", "hybrid+graph"),
        ("hybrid+rerank", "hybrid+rerank+graph"),
        ("hybrid+rerank", "hybrid+rerank+graph[rrf-final]"),
    ):
        for metric in ("recall@5", "recall@10", "ndcg@10", "mrr@10"):
            ids = [q["id"] for q in answerable]
            b = [per_query[base][i][metric] for i in ids]
            c = [per_query[cand][i][metric] for i in ids]
            ci = paired_bootstrap_ci(b, c, seed=ctx.seed)
            comparisons.append(
                Comparison(
                    baseline=base,
                    candidate=cand,
                    metric=metric,
                    baseline_value=round(mean(b), 4),
                    candidate_value=round(mean(c), 4),
                    delta=round(ci.mean_delta, 4),
                    ci_low=round(ci.low, 4),
                    ci_high=round(ci.high, 4),
                    significant=ci.excludes_zero,
                )
            )
    by_name = {mr.name: mr for mr in modes}
    env = environment()
    best = by_name["hybrid+rerank+graph"].overall
    baseline = by_name["hybrid+rerank"].overall
    summary: dict[str, float | str] = {
        "hybrid+rerank_recall@10": baseline["recall@10"],
        "hybrid+rerank+graph_recall@10": best["recall@10"],
        "hybrid+rerank_ndcg@10": baseline["ndcg@10"],
        "hybrid+rerank+graph_ndcg@10": best["ndcg@10"],
        "hybrid+rerank_mrr@10": baseline["mrr@10"],
        "hybrid+rerank+graph_mrr@10": best["mrr@10"],
        "hybrid+rerank+graph[rrf-final]_recall@10": by_name[
            "hybrid+rerank+graph[rrf-final]"
        ].overall["recall@10"],
        "hybrid+rerank+graph[rrf-final]_ndcg@10": by_name["hybrid+rerank+graph[rrf-final]"].overall[
            "ndcg@10"
        ],
        "hybrid+rerank+graph[rrf-final]_mrr@10": by_name["hybrid+rerank+graph[rrf-final]"].overall[
            "mrr@10"
        ],
        "graph_p95_ms": by_name["hybrid+rerank+graph"].candidates.get("graph_p95_ms", 0.0),
        "modes": ", ".join(by_name),
    }
    conclusions = tuple(
        f"{c.candidate} vs {c.baseline}: {c.metric} {c.baseline_value:.3f} -> "
        f"{c.candidate_value:.3f} "
        f"({c.delta:+.3f}, 95% CI {c.ci_low:+.3f} to {c.ci_high:+.3f}); "
        f"{'a significant' if c.significant else 'no significant'} difference."
        for c in comparisons
        if c.metric in ("recall@10", "ndcg@10")
    )
    return EvaluationReport(
        run_id=make_run_id("graphrag", env.git_sha),
        kind="graphrag",
        created_at=datetime.now(UTC),
        title="GraphRAG retrieval: hybrid vs hybrid + knowledge graph (retrieval level, no LLM)",
        dataset=DatasetRef(
            name=data["name"],
            version=data["version"],
            split="eval",
            content_sha256=data["_sha256"],
            num_queries=len(questions),
            num_pages=len(ctx.dataset.pages),
            num_blocks=len(ctx.dataset.blocks()),
        ),
        config=_base_config(ctx, {"scored_queries": "answerable questions only"}),
        environment=env,
        modes=tuple(modes),
        comparisons=tuple(comparisons),
        summary=summary,
        conclusions=conclusions,
        limitations=LIMITATIONS,
        details={
            "unanswerable": unanswerable_stats,
            "abstention_threshold": threshold,
            "question_types": {
                t: sum(1 for q in questions if q["type"] == t) for t in data["types"]
            },
            "graph_build": {k: v for k, v in ctx.build.items() if k != "workspace_id"},
        },
    )


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1) + "\n")


async def write_export(ctx: GraphEvalContext, path: Path) -> dict[str, Any]:
    async with ctx.engines.worker_sessions()() as session:
        data = await export_graph(session, ctx.seeded.workspace_id)
    meta: dict[str, Any] = data["meta"]
    meta["dataset"] = "workspace-eval 1.0.0, eval split (SYNTHETIC Lumora Robotics corpus)"
    meta["workspace_id"] = "eval-workspace"
    await asyncio.to_thread(_write_json, path, data)
    return meta


# ------------------------------------------------------------------ CLI
async def _run(args: argparse.Namespace) -> list[Path]:
    problems = validate_datasets(load_split("eval"), load_gold(), load_questions())
    if problems:
        raise SystemExit("invalid graph datasets:\n" + "\n".join(f"- {p}" for p in problems))
    ctx = await prepare(args.database, device=args.device, seed=args.seed)
    reports_dir: Path = args.reports_dir or get_settings().eval_reports_dir
    written: list[Path] = []
    try:
        if args.export:
            meta = await write_export(ctx, args.export.expanduser())
            logger.info(
                "graph export written: %s nodes, %s edges", meta["node_count"], meta["edge_count"]
            )
        if args.command in ("graph", "all"):
            written.append(write_report(await extraction_report(ctx), reports_dir))
        if args.command in ("graphrag", "all"):
            written.append(write_report(await graphrag_report(ctx), reports_dir))
    finally:
        await ctx.engines.dispose()
    return written


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for noisy in ("sqlalchemy", "devasya_api.graph", "devasya_api.retrieval", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(prog="python -m devasya_api.evaluation.graph_eval")
    parser.add_argument("command", choices=["graph", "graphrag", "all"])
    parser.add_argument("--database", default="devasya_tmp_graph_eval")
    parser.add_argument("--device", default="cpu", choices=["cpu", "mps", "cuda", "auto"])
    parser.add_argument("--seed", type=int, default=1234)
    parser.add_argument("--reports-dir", type=Path, default=None)
    parser.add_argument("--export", type=Path, default=None)
    args = parser.parse_args(argv)
    for path in asyncio.run(_run(args)):
        print(path)


if __name__ == "__main__":
    main()
