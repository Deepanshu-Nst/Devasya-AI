"""System retrieval evaluation: real Postgres, real models, the real retrieval service."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from devasya_ml._device import DeviceChoice
from devasya_ml.common.artifacts import ModelArtifact
from devasya_ml.evaluation.dataset import EvalDataset, load_split, manifest_entry
from devasya_ml.evaluation.report import (
    Comparison,
    DatasetRef,
    EvaluationReport,
    ModelRef,
    ModeReport,
    RerankEffect,
    RunConfig,
    TrainingSummary,
)
from devasya_ml.reranking.cross_encoder import (
    DEFAULT_RERANKER_MODEL,
    CrossEncoderReranker,
    RerankerModelSpec,
)

from devasya_api.core.config import Settings, get_settings
from devasya_api.evaluation import models as m
from devasya_api.evaluation.artifacts import make_run_id
from devasya_api.evaluation.infra import Engines, environment, make_engines
from devasya_api.evaluation.scoring import compare, rerank_effect, score_mode
from devasya_api.evaluation.seed import (
    SeededWorkspace,
    count_rows,
    index_workspace,
    seed_pages,
)
from devasya_api.evaluation.systems import QueryRun, SystemSpec, run_system
from devasya_api.knowledge.providers import AsyncReranker

logger = logging.getLogger("devasya_api.evaluation")
TOP_K = 10
Kind = Literal["retrieval", "embedding", "reranker"]

LIMITATIONS = (
    "The dataset is synthetic and small (about 150 scored queries over 45 pages). Differences "
    "of a few points are within noise; see the paired bootstrap intervals.",
    "Queries were written by the same authors as the pages, so wording overlap is higher than "
    "in real workspaces. Absolute numbers are optimistic; use them to compare configurations.",
    "One workspace, English only, short blocks. Latency numbers of this run come from a "
    "small database; see the benchmark report for scale.",
)


@dataclass
class EvalContext:
    settings: Settings
    engines: Engines
    dataset: EvalDataset
    seeded: SeededWorkspace
    device: DeviceChoice
    seed: int
    embedders: dict[str, m.Loaded] = field(default_factory=dict)
    rerankers: dict[str, tuple[AsyncReranker, CrossEncoderReranker]] = field(default_factory=dict)
    load_seconds: dict[str, float] = field(default_factory=dict)


def eval_settings(base: Settings | None = None) -> Settings:
    settings = base or get_settings()
    return settings.model_copy(update={"embedding_provider": "local", "reranker_provider": "local"})


async def prepare(
    database: str, *, device: DeviceChoice, seed: int, embeddings: list[str]
) -> EvalContext:
    settings = eval_settings()
    engines = make_engines(settings, database)
    dataset = load_split("eval")
    entry = manifest_entry(dataset)
    seeded = await seed_pages(engines, list(dataset.pages), label=f"eval:{entry.content_sha256}")
    ctx = EvalContext(settings, engines, dataset, seeded, device, seed)
    for name in embeddings:
        loaded = m.make_embedder(m.EMBEDDING_SPECS[name], device=device)
        started = time.perf_counter()
        await loaded.embedder.load()
        ctx.load_seconds[f"embedding:{name}"] = time.perf_counter() - started
        ctx.embedders[name] = loaded
        stats = await index_workspace(engines, loaded.embedder, settings, seeded)
        blocks, embedded = await count_rows(engines, seeded.workspace_id, loaded.embedder.model_key)
        logger.info("indexed %s: %d/%d blocks (%.1fs)", name, embedded, blocks, stats.seconds)
    return ctx


async def load_reranker(
    ctx: EvalContext,
    name: str,
    spec: RerankerModelSpec | None = None,
    display_name: str | None = None,
) -> ModelRef:
    spec = spec or m.RERANKER_SPECS[name]
    reranker, inner = m.make_reranker(spec, device=ctx.device)
    started = time.perf_counter()
    await reranker.load()
    ctx.load_seconds[f"reranker:{name}"] = time.perf_counter() - started
    ctx.rerankers[name] = (reranker, inner)
    ref = m.reranker_ref(spec, inner, role=f"reranker:{name}")
    return ref.model_copy(update={"name": display_name}) if display_name else ref


async def run_specs(
    ctx: EvalContext, specs: list[SystemSpec]
) -> tuple[dict[str, ModeReport], dict[str, list[QueryRun]]]:
    reports: dict[str, ModeReport] = {}
    runs: dict[str, list[QueryRun]] = {}
    for spec in specs:
        embedder = ctx.embedders[spec.embedder].embedder if spec.embedder else None
        reranker = ctx.rerankers[spec.reranker][0] if spec.reranker else None
        logger.info("running %s", spec.name)
        result = await run_system(
            ctx.engines,
            ctx.seeded,
            ctx.settings,
            ctx.dataset.queries,
            spec,
            embedder=embedder,
            reranker=reranker,
            top_k=TOP_K,
        )
        runs[spec.name] = result
        reports[spec.name] = score_mode(
            ctx.dataset, spec, result, abstention_threshold=ctx.settings.ask_min_rerank_score
        )
    return reports, runs


def _conclusions(comparisons: list[Comparison]) -> tuple[str, ...]:
    lines: list[str] = []
    for c in comparisons:
        if c.metric != "ndcg@10":
            continue
        verdict = "a significant" if c.significant else "no significant"
        lines.append(
            f"{c.candidate} vs {c.baseline}: nDCG@10 {c.baseline_value:.3f} -> "
            f"{c.candidate_value:.3f} ({c.delta:+.3f}, 95% CI {c.ci_low:+.3f} to "
            f"{c.ci_high:+.3f}); "
            f"{verdict} difference."
        )
    return tuple(lines)


def build_report(
    ctx: EvalContext,
    kind: Kind,
    title: str,
    reports: dict[str, ModeReport],
    comparisons: list[Comparison],
    effects: list[RerankEffect],
    models: list[ModelRef],
    notes: dict[str, str],
) -> EvaluationReport:
    env = environment()
    entry = manifest_entry(ctx.dataset)
    s = ctx.settings
    best = max(reports.values(), key=lambda r: r.overall["ndcg@10"])
    summary: dict[str, float | str] = {
        "best_mode": best.name,
        "best_ndcg@10": round(best.overall["ndcg@10"], 4),
        "best_recall@10": round(best.overall["recall@10"], 4),
        "best_mrr@10": round(best.overall["mrr@10"], 4),
        "modes": ", ".join(reports),
    }
    return EvaluationReport(
        run_id=make_run_id(kind, env.git_sha),
        kind=kind,
        created_at=datetime.now(UTC),
        title=title,
        dataset=DatasetRef(
            name=ctx.dataset.name,
            version=ctx.dataset.version,
            split=ctx.dataset.split,
            content_sha256=entry.content_sha256,
            num_queries=len(ctx.dataset.queries),
            num_pages=len(ctx.dataset.pages),
            num_blocks=len(ctx.dataset.blocks()),
        ),
        config=RunConfig(
            seed=ctx.seed,
            top_k=TOP_K,
            lexical_candidates=s.retrieval_lexical_candidates,
            semantic_candidates=s.retrieval_semantic_candidates,
            rrf_k=s.retrieval_rrf_k,
            rerank_candidates=s.retrieval_rerank_candidates,
            models=tuple(models),
            notes={
                **notes,
                "database": ctx.engines.database,
                "model_load_seconds": ", ".join(
                    f"{k}={v:.1f}" for k, v in ctx.load_seconds.items()
                ),
            },
        ),
        environment=env,
        modes=tuple(reports.values()),
        comparisons=tuple(comparisons),
        rerank_effects=tuple(effects),
        summary=summary,
        conclusions=_conclusions(comparisons),
        limitations=LIMITATIONS,
    )


def _pairs(
    ctx: EvalContext, reports: dict[str, ModeReport], pairs: list[tuple[str, str]]
) -> list[Comparison]:
    out: list[Comparison] = []
    for base, cand in pairs:
        out += compare(ctx.dataset, reports[base], reports[cand], seed=ctx.seed)
    return out


async def retrieval_report(ctx: EvalContext) -> EvaluationReport:
    await load_reranker(ctx, "minilm-l6")
    emb = ctx.embedders["bge-small"]
    specs = [
        SystemSpec("lexical", "PostgreSQL full-text only", "lexical"),
        SystemSpec("semantic", "bge-small vectors only (HNSW)", "semantic", embedder="bge-small"),
        SystemSpec("hybrid", "lexical + semantic fused with RRF", "hybrid", embedder="bge-small"),
        SystemSpec(
            "hybrid+rerank",
            "hybrid, top 30 reranked by ms-marco MiniLM-L6",
            "hybrid",
            rerank=True,
            embedder="bge-small",
            reranker="minilm-l6",
        ),
    ]
    reports, runs = await run_specs(ctx, specs)
    comparisons = _pairs(
        ctx,
        reports,
        [("lexical", "hybrid"), ("semantic", "hybrid"), ("hybrid", "hybrid+rerank")],
    )
    effects = [
        rerank_effect(
            ctx.dataset, "hybrid", "hybrid+rerank", runs["hybrid"], runs["hybrid+rerank"], k=TOP_K
        )
    ]
    inner = ctx.rerankers["minilm-l6"][1]
    models = [
        m.embedding_ref(emb),
        m.reranker_ref(DEFAULT_RERANKER_MODEL, inner, "reranker"),
    ]
    return build_report(
        ctx,
        "retrieval",
        "Retrieval ablation: lexical, semantic, hybrid RRF, hybrid + Cross-Encoder",
        reports,
        comparisons,
        effects,
        models,
        {"scored_queries": "answerable queries only"},
    )


async def embedding_report(ctx: EvalContext) -> EvaluationReport:
    specs = []
    for name, label in (("bge-small", "bge-small-en-v1.5"), ("all-minilm", "all-MiniLM-L6-v2")):
        specs.append(
            SystemSpec(f"semantic[{label}]", f"vectors only, {label}", "semantic", embedder=name)
        )
        specs.append(SystemSpec(f"hybrid[{label}]", f"RRF with {label}", "hybrid", embedder=name))
    reports, _ = await run_specs(ctx, specs)
    comparisons = _pairs(
        ctx,
        reports,
        [
            ("semantic[bge-small-en-v1.5]", "semantic[all-MiniLM-L6-v2]"),
            ("hybrid[bge-small-en-v1.5]", "hybrid[all-MiniLM-L6-v2]"),
        ],
    )
    models = [m.embedding_ref(ctx.embedders[k]) for k in ("bge-small", "all-minilm")]
    return build_report(
        ctx,
        "embedding",
        "Embedding comparison: bge-small-en-v1.5 vs all-MiniLM-L6-v2",
        reports,
        comparisons,
        [],
        models,
        {"table": "block_embeddings (384 dimensions, separate model_key per model)"},
    )


async def reranker_report(
    ctx: EvalContext, *, finetuned: Path | None, finetuned_label: str = "finetuned"
) -> EvaluationReport:
    models: list[ModelRef] = []
    specs = [SystemSpec("hybrid", "no reranking", "hybrid", embedder="bge-small")]
    pairs: list[tuple[str, str]] = []
    for key in ("minilm-l6", "bge-reranker-base"):
        models.append(await load_reranker(ctx, key))
        name = f"hybrid+rerank[{key}]"
        specs.append(
            SystemSpec(
                name,
                f"top 30 reranked by {key}",
                "hybrid",
                rerank=True,
                embedder="bge-small",
                reranker=key,
            )
        )
        pairs.append(("hybrid", name))
    if finetuned is not None:
        spec = RerankerModelSpec.model_construct(
            name=str(finetuned), revision="0" * 40, max_length=512
        )
        models.append(
            await load_reranker(
                ctx, finetuned_label, spec, display_name=f"artifact:reranking/{finetuned.name}"
            )
        )
        name = f"hybrid+rerank[{finetuned_label}]"
        specs.append(
            SystemSpec(
                name,
                "top 30 reranked by the fine-tuned MiniLM-L6",
                "hybrid",
                rerank=True,
                embedder="bge-small",
                reranker=finetuned_label,
            )
        )
        pairs += [("hybrid", name), ("hybrid+rerank[minilm-l6]", name)]
    reports, runs = await run_specs(ctx, specs)
    comparisons = _pairs(ctx, reports, pairs)
    effects = [rerank_effect(ctx.dataset, b, c, runs[b], runs[c], k=TOP_K) for b, c in pairs]
    models.insert(0, m.embedding_ref(ctx.embedders["bge-small"]))
    report = build_report(
        ctx,
        "reranker",
        "Reranker comparison on hybrid candidates",
        reports,
        comparisons,
        effects,
        models,
        {},
    )
    if finetuned is not None:
        training = _training_summary(finetuned)
        report = report.model_copy(update={"training": training})
    return report


def _training_summary(artifact_dir: Path) -> TrainingSummary:
    """Describe the fine-tuned artifact that was evaluated (read from its own metadata)."""
    meta = ModelArtifact.model_validate_json((artifact_dir / "artifact.json").read_text())
    config = json.loads((artifact_dir / "train_config.json").read_text())
    summary = json.loads((artifact_dir / "training_summary.json").read_text())
    base, _, revision = meta.base_model.partition("@")
    return TrainingSummary(
        ran=True,
        status="completed; evaluated on the eval split (never trained on)",
        base_model=base,
        base_revision=revision,
        artifact_version=meta.version,
        train_examples=int(summary["examples"]),
        seconds=float(summary["seconds"]),
        epochs=int(config["epochs"]),
        final_loss=meta.metrics.get("final_epoch_loss"),
        config={k: str(v) for k, v in config.items()},
    )
