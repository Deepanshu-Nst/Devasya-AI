"""Link prediction on a Devasya knowledge-graph export: heuristics vs GraphSAGE.

    uv run python -m devasya_ml.graph.evaluate --graph ~/devasya-m6m8/graph-export/lumora-eval.json

Steps: load and validate the export (usable edges only), deterministic split with a
training spanning forest (``graph.data.split_edges``), heuristics (common neighbours,
Jaccard, Adamic-Adar, preferential attachment) on the training graph, GraphSAGE trained with
the config seed (artifact) plus ``extra_seeds`` (mean and spread). Metrics on validation and
test: ROC-AUC and average precision against sampled non-edges, Hits@10/20 and MRR of each
test edge against up to ``ranking_negatives`` corrupted tails. Writes a ``link_prediction``
report and the artifact ``ml/artifacts/link_prediction/<version>/`` (skipped with
``--no-artifact`` or when the version exists).
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devasya_ml.common.artifacts import ModelArtifact
from devasya_ml.evaluation.report import EvaluationReport, RunConfig
from devasya_ml.graph.data import Edge, Graph, Split, load_export, ranking_candidates, split_edges
from devasya_ml.graph.heuristics import Scorer, adjacency, heuristic_scorers
from devasya_ml.graph.metrics import average_precision, hits_and_mrr, rank_of_positive, roc_auc
from devasya_ml.graph.sage import SageConfig, SageResult, train_sage
from devasya_ml.registry import sha256_file
from devasya_ml.training.common import (
    ARTIFACTS_DIR,
    ML_ROOT,
    REPORTS_DIR,
    dump_json,
    environment,
    git_sha,
    run_id,
    write_report,
)
from devasya_ml.training.config import LinkPredictionConfig, load_link_prediction_config

BatchScorer = Any  # Callable[[list[Edge]], list[float]]


def _batch(scorer: Scorer) -> BatchScorer:
    return lambda pairs: [scorer(u, v) for u, v in pairs]


def score_method(
    score: BatchScorer, split: Split, ranking: list[tuple[Edge, list[Edge]]]
) -> dict[str, float]:
    out: dict[str, float] = {}
    for name, pos, neg in (("val", split.val, split.val_neg), ("test", split.test, split.test_neg)):
        if pos:
            p, n = score(pos), score(neg)
            out[f"{name}_auc"] = roc_auc(p, n)
            out[f"{name}_ap"] = average_precision(p, n)
    ranks = []
    for positive, negatives in ranking:
        scores = score([positive, *negatives])
        ranks.append(rank_of_positive(scores[0], scores[1:]))
    if ranks:
        out.update({f"test_{k}": v for k, v in hits_and_mrr(ranks).items()})
    return out


def graph_stats(graph: Graph) -> dict[str, Any]:
    by_type: dict[str, int] = {}
    for t in graph.node_types:
        by_type[t] = by_type.get(t, 0) + 1
    edge_types: dict[str, int] = {}
    for t in graph.edge_types.values():
        edge_types[t] = edge_types.get(t, 0) + 1
    degrees = [len(a) for a in adjacency(graph.num_nodes, graph.edges)]
    return {
        "nodes": graph.num_nodes,
        "usable_edges": len(graph.edges),
        "isolated_nodes": sum(d == 0 for d in degrees),
        "mean_degree": round(sum(degrees) / max(1, len(degrees)), 3),
        "max_degree": max(degrees, default=0),
        "nodes_by_type": dict(sorted(by_type.items())),
        "edges_by_type": dict(sorted(edge_types.items())),
        "dropped_edges": graph.dropped,
    }


def run(
    graph_path: Path,
    cfg: LinkPredictionConfig,
    *,
    reports_dir: Path,
    artifacts_root: Path | None,
) -> Path:
    import torch
    from safetensors.torch import save_file

    graph = load_export(graph_path)
    if len(graph.edges) < cfg.min_edges:
        raise SystemExit(
            f"graph has {len(graph.edges)} usable edges; at least {cfg.min_edges} are needed"
        )
    torch.set_num_threads(min(4, torch.get_num_threads()))
    split = split_edges(
        graph, val_frac=cfg.val_fraction, test_frac=cfg.test_fraction, seed=cfg.seed
    )
    if not split.test:
        raise SystemExit("no test edges after keeping the spanning forest (graph is a forest)")
    ranking = ranking_candidates(
        split, graph.num_nodes, split.test, cfg.ranking_negatives, cfg.seed
    )
    adj = adjacency(graph.num_nodes, split.train)
    results: dict[str, dict[str, float]] = {
        name: score_method(_batch(fn), split, ranking)
        for name, fn in heuristic_scorers(adj).items()
    }
    vocab = graph.type_vocab()
    sage_cfg = SageConfig(
        hidden=cfg.hidden,
        dropout=cfg.dropout,
        learning_rate=cfg.learning_rate,
        weight_decay=cfg.weight_decay,
        max_epochs=cfg.max_epochs,
        patience=cfg.patience,
        min_epochs=cfg.min_epochs,
        supervision_ratio=cfg.supervision_ratio,
        embedding_dim=cfg.embedding_dim,
    )
    per_seed: dict[str, dict[str, float]] = {}
    main_result: SageResult | None = None
    started = time.perf_counter()
    for seed in (cfg.seed, *cfg.extra_seeds):
        t0 = time.perf_counter()
        result = train_sage(graph, split, vocab, sage_cfg, seed)
        metrics = score_method(result.scores, split, ranking)
        per_seed[str(seed)] = {
            **metrics,
            "best_epoch": float(result.best_epoch),
            "epochs_run": float(result.epochs_run),
            "seconds": time.perf_counter() - t0,
        }
        if seed == cfg.seed:
            main_result = result
    sage_seconds = time.perf_counter() - started
    assert main_result is not None
    results["graphsage"] = {
        k: v for k, v in per_seed[str(cfg.seed)].items() if k.startswith(("val_", "test_"))
    }
    keys = [k for k in results["graphsage"]]
    spread = {
        k: {
            "mean": statistics.fmean(s[k] for s in per_seed.values()),
            "stdev": statistics.pstdev(s[k] for s in per_seed.values()),
        }
        for k in keys
    }
    best_heuristic = max(
        (n for n in results if n != "graphsage"), key=lambda n: results[n].get("test_auc", 0.0)
    )
    sha = git_sha()
    artifact_path: str = "not written"
    if artifacts_root is not None:
        target = artifacts_root / "link_prediction" / cfg.version
        if target.exists():
            artifact_path = f"skipped: {cfg.version} exists"
        else:
            target.mkdir(parents=True)
            save_file(
                {k: v.contiguous() for k, v in main_result.model.state_dict().items()},
                str(target / "model.safetensors"),
            )
            dump_json(target / "node_types.json", {"node_types": vocab, "degree_feature": True})
            (target / "train_config.json").write_text(cfg.model_dump_json(indent=1) + "\n")
            artifact = ModelArtifact(
                name=cfg.name,
                version=cfg.version,
                task="link_prediction",
                base_model="none (trained from scratch, GraphSAGE mean, 2 layers)",
                dataset_version=f"graph-export-{graph.sha256[:12]}",
                metrics={k: round(v, 4) for k, v in results["graphsage"].items()},
                created_at=datetime.now(UTC),
                git_sha=sha[:40],
                weights_sha256=sha256_file(target / "model.safetensors"),
            )
            (target / "artifact.json").write_text(artifact.model_dump_json(indent=1) + "\n")
            artifact_path = f"artifacts/link_prediction/{cfg.version}"

    g, h = results["graphsage"], results[best_heuristic]
    beats = g.get("test_auc", 0) > h.get("test_auc", 0)
    report = EvaluationReport(
        run_id=run_id("link-prediction", sha),
        kind="link_prediction",
        created_at=datetime.now(UTC),
        title=f"Link prediction on {graph_path.name}: heuristics vs GraphSAGE",
        config=RunConfig(
            seed=cfg.seed,
            top_k=20,
            k_values=(10, 20),
            lexical_candidates=0,
            semantic_candidates=0,
            rrf_k=0,
            rerank_candidates=0,
            notes={
                "graph": graph_path.name,
                "graph_sha256": graph.sha256,
                "split": (
                    f"spanning forest kept in train; val {cfg.val_fraction}, test "
                    f"{cfg.test_fraction} of usable edges; held-out edges removed from "
                    "message passing; one sampled non-edge per positive for AUC/AP"
                ),
                "ranking": f"each test edge vs up to {cfg.ranking_negatives} corrupted tails",
                "graphsage": (
                    f"node-type one-hot + log degree + learnable {cfg.embedding_dim}-d node "
                    f"embedding; 2 x SAGE(mean), hidden {cfg.hidden}, Hadamard MLP decoder, "
                    f"BCE; early stopping on val AUC (min {cfg.min_epochs} epochs, patience "
                    f"{cfg.patience})"
                ),
                "seeds": ", ".join(str(s) for s in (cfg.seed, *cfg.extra_seeds)),
                "artifact": artifact_path,
            },
        ),
        environment=environment(sha),
        summary={
            "nodes": graph.num_nodes,
            "usable_edges": len(graph.edges),
            "graphsage_test_auc": round(g.get("test_auc", 0.0), 4),
            "graphsage_test_auc_mean_over_seeds": round(spread["test_auc"]["mean"], 4),
            "best_heuristic": best_heuristic,
            "best_heuristic_test_auc": round(h.get("test_auc", 0.0), 4),
            "graphsage_seconds_all_seeds": round(sage_seconds, 1),
        },
        details={
            "methods": {n: {k: round(v, 4) for k, v in r.items()} for n, r in results.items()},
            "graphsage_per_seed": {
                s: {k: round(v, 4) for k, v in r.items()} for s, r in per_seed.items()
            },
            "graphsage_mean_stdev": {
                k: {m: round(x, 4) for m, x in v.items()} for k, v in spread.items()
            },
            "split": split.counts(),
            "graph": graph_stats(graph),
        },
        conclusions=(
            f"GraphSAGE test ROC-AUC {g.get('test_auc', 0):.3f} (mean over "
            f"{len(per_seed)} seeds {spread['test_auc']['mean']:.3f} +- "
            f"{spread['test_auc']['stdev']:.3f}) vs best heuristic {best_heuristic} "
            f"{h.get('test_auc', 0):.3f}: GraphSAGE "
            f"{'beats' if beats else 'does not beat'} the best heuristic on this graph.",
        ),
        limitations=(
            f"{len(split.test)} test edges; metric differences of a few points are within "
            "split noise.",
            "Edges include inferred (extracted) relations; the model learns the extractor's "
            "patterns as well as the workspace structure.",
        ),
    )
    out = write_report(report, reports_dir)
    print(json.dumps({"report": str(out), **report.summary}))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, required=True)
    parser.add_argument(
        "--config", type=Path, default=ML_ROOT / "training" / "graph_ml.config.json"
    )
    parser.add_argument("--reports-dir", type=Path, default=REPORTS_DIR)
    parser.add_argument("--artifacts-root", type=Path, default=ARTIFACTS_DIR)
    parser.add_argument("--no-artifact", action="store_true")
    args = parser.parse_args()
    graph_path = args.graph.expanduser()
    if not graph_path.is_file():
        raise SystemExit(f"graph export not found: {graph_path}")
    run(
        graph_path,
        load_link_prediction_config(args.config),
        reports_dir=args.reports_dir,
        artifacts_root=None if args.no_artifact else args.artifacts_root,
    )


if __name__ == "__main__":
    main()
