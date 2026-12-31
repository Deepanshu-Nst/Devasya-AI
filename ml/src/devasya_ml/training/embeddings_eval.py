"""Base vs fine-tuned Bi-Encoder on the EVAL split (exact dense retrieval, no database).

    uv run python -m devasya_ml.training.embeddings_eval --artifact artifacts/embeddings/0.1.0

Both models run through the serving wrapper ``devasya_ml.embeddings.BiEncoder`` (same query
instruction, normalisation and passage layout as the API indexer). The artifact is verified
by the registry first. Every answerable eval query ranks all eval blocks; metrics are
Recall@5/10, Precision@5/10, MRR@10, nDCG@10, Hit@1, per-query latency (query embedding +
exact search, p50/p95), and a seeded paired bootstrap CI for the fine-tuned minus base
difference. Writes an ``embedding`` report.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from devasya_ml._device import DeviceChoice
from devasya_ml.embeddings import DEFAULT_EMBEDDING_MODEL, BiEncoder
from devasya_ml.evaluation.dataset import load_split, manifest_entry
from devasya_ml.evaluation.latency import summarize_latency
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
from devasya_ml.registry import require_valid
from devasya_ml.training.common import ML_ROOT, REPORTS_DIR, environment, git_sha, run_id
from devasya_ml.training.common import write_report as _write
from devasya_ml.training.dense import DenseRun, evaluate_dense

COMPARED = ("ndcg@10", "recall@10", "mrr@10", "precision@5")


def _run(encoder: BiEncoder) -> DenseRun:
    dataset = load_split("eval")
    encoder.load()
    return evaluate_dense(
        dataset,
        dataset.queries,
        encode_documents=encoder.embed_documents,
        encode_query=lambda texts: [encoder.embed_query(t) for t in texts],
    )


def _mode(name: str, description: str, run: DenseRun, types: Mapping[str, str]) -> ModeReport:
    return ModeReport(
        name=name,
        description=description,
        scored_queries=len(run.per_query),
        overall={k: round(v, 4) for k, v in run.overall.items()},
        by_type={t: {k: round(v, 4) for k, v in m.items()} for t, m in run.by_type.items()},
        latency=summarize_latency(run.latencies_ms),
        per_query=tuple(
            QueryScore(
                query_id=qid,
                type=types[qid],
                metrics={k: round(v, 4) for k, v in m.items()},
                first_relevant_rank=run.first_relevant_rank[qid],
            )
            for qid, m in run.per_query.items()
        ),
        sanity={"index_seconds": round(run.index_seconds, 2)},
    )


def evaluate(artifact_dir: Path, *, device: DeviceChoice, seed: int, reports_dir: Path) -> Path:
    record = require_valid(artifact_dir, task="embeddings")
    dataset = load_split("eval")
    types = {q.id: q.type for q in dataset.queries}
    base = BiEncoder(DEFAULT_EMBEDDING_MODEL, device=device, local_files_only=True)
    tuned = BiEncoder(
        DEFAULT_EMBEDDING_MODEL,
        device=device,
        local_dir=artifact_dir,
        model_key=str(record.model_key),
    )
    runs = {"base": _run(base), "finetuned": _run(tuned)}
    names = {
        "base": f"dense[{DEFAULT_EMBEDDING_MODEL.name}]",
        "finetuned": f"dense[{record.model_key}]",
    }
    comparisons = []
    qids = sorted(runs["base"].per_query)
    for metric in COMPARED:
        b = [runs["base"].per_query[q][metric] for q in qids]
        c = [runs["finetuned"].per_query[q][metric] for q in qids]
        ci = paired_bootstrap_ci(b, c, seed=seed)
        comparisons.append(
            Comparison(
                baseline=names["base"],
                candidate=names["finetuned"],
                metric=metric,
                baseline_value=round(sum(b) / len(b), 4),
                candidate_value=round(sum(c) / len(c), 4),
                delta=round(ci.mean_delta, 4),
                ci_low=round(ci.low, 4),
                ci_high=round(ci.high, 4),
                significant=ci.excludes_zero,
            )
        )
    better = sum(
        runs["finetuned"].per_query[q]["ndcg@10"] > runs["base"].per_query[q]["ndcg@10"]
        for q in qids
    )
    worse = sum(
        runs["finetuned"].per_query[q]["ndcg@10"] < runs["base"].per_query[q]["ndcg@10"]
        for q in qids
    )
    entry = manifest_entry(dataset)
    sha = git_sha()
    ndcg = next(c for c in comparisons if c.metric == "ndcg@10")
    verdict = (
        "improves"
        if ndcg.significant and ndcg.delta > 0
        else "degrades"
        if ndcg.significant
        else "does not significantly change"
    )
    report = EvaluationReport(
        run_id=run_id("embedding-finetune", sha),
        kind="embedding",
        created_at=datetime.now(UTC),
        title=f"Bi-Encoder: base bge-small-en-v1.5 vs fine-tuned {record.model_key}",
        dataset=DatasetRef(
            name=dataset.name,
            version=dataset.version,
            split="eval",
            content_sha256=entry.content_sha256,
            num_queries=len(dataset.queries),
            num_pages=len(dataset.pages),
            num_blocks=len(dataset.blocks()),
        ),
        config=RunConfig(
            seed=seed,
            top_k=10,
            lexical_candidates=0,
            semantic_candidates=len(dataset.blocks()),
            rrf_k=0,
            rerank_candidates=0,
            models=(
                ModelRef(
                    role="embedding:base",
                    name=DEFAULT_EMBEDDING_MODEL.name,
                    revision=DEFAULT_EMBEDDING_MODEL.revision,
                    dimensions=384,
                    device=base.device,
                ),
                ModelRef(
                    role="embedding:finetuned",
                    name=str(record.model_key),
                    revision=(record.sha256 or "")[:40],
                    dimensions=384,
                    device=tuned.device,
                ),
            ),
            notes={
                "retrieval": "exact cosine over all eval blocks (no ANN index, no database)",
                "artifact": f"artifacts/embeddings/{record.version}",
                "artifact_dataset": str(record.dataset_version),
                "latency": "per query: query embedding + exact search, one query at a time",
            },
        ),
        environment=environment(sha),
        modes=(
            _mode(names["base"], "Base Bi-Encoder, dense only", runs["base"], types),
            _mode(
                names["finetuned"], "Fine-tuned Bi-Encoder, dense only", runs["finetuned"], types
            ),
        ),
        comparisons=tuple(comparisons),
        summary={
            "ndcg@10_base": ndcg.baseline_value,
            "ndcg@10_finetuned": ndcg.candidate_value,
            "ndcg@10_delta": ndcg.delta,
            "queries_better": better,
            "queries_worse": worse,
        },
        conclusions=(
            f"On {len(qids)} answerable eval queries the fine-tuned model {verdict} nDCG@10 "
            f"({ndcg.baseline_value:.3f} -> {ndcg.candidate_value:.3f}, delta {ndcg.delta:+.3f}, "
            f"95% CI [{ndcg.ci_low:+.3f}, {ndcg.ci_high:+.3f}]); "
            f"{better} queries better, {worse} worse.",
        ),
        limitations=(
            "Synthetic workspace (45 eval pages, 416 blocks); the TRAIN split has only 13 pages.",
            "Dense-only exact search; the production path adds lexical RRF and a reranker.",
        ),
    )
    out = _write(report, reports_dir)
    print(json.dumps({"report": str(out), **report.summary}))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--artifact", type=Path, default=ML_ROOT / "artifacts" / "embeddings" / "0.1.0"
    )
    parser.add_argument("--device", default="cpu", choices=["cpu", "mps", "cuda", "auto"])
    parser.add_argument("--seed", type=int, default=1234)
    parser.add_argument("--reports-dir", type=Path, default=REPORTS_DIR)
    args = parser.parse_args()
    evaluate(args.artifact, device=args.device, seed=args.seed, reports_dir=args.reports_dir)


if __name__ == "__main__":
    main()
