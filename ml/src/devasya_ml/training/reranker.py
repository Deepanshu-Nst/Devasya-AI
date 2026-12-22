"""Fine-tune the Cross-Encoder reranker on the TRAIN split and register the artifact.

    uv run python -m devasya_ml.training.reranker --config training/reranker.config.json

Steps: validate the config and the TRAIN split (hash-checked against the manifest, disjoint
from the eval split), mine hard negatives, train with a binary cross-entropy loss, score a
held-out slice of the TRAIN queries before and after, write the weights plus ``artifact.json``
(``ModelArtifact``) under the git-ignored ``ml/artifacts/reranking/<version>/``, and write a
``reranker-training`` report. The eval split is never read for training; evaluation of the
artifact on it is done by ``python -m devasya_api.evaluation reranker --finetuned <dir>``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import subprocess  # noqa: S404 - fixed argument lists only
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devasya_ml.common.artifacts import ModelArtifact
from devasya_ml.evaluation.dataset import EvalDataset, load_split, manifest_entry
from devasya_ml.evaluation.metrics import mean, ndcg_at_k, reciprocal_rank_at_k
from devasya_ml.evaluation.render import render_markdown
from devasya_ml.evaluation.report import (
    Environment,
    EvaluationReport,
    ModelRef,
    RunConfig,
    TrainingSummary,
)
from devasya_ml.evaluation.validate import check_disjoint
from devasya_ml.training.config import RerankerTrainConfig, load_config
from devasya_ml.training.data import Example, build_examples, passage_text, split_queries

ML_ROOT = Path(__file__).resolve().parents[3]
HARDWARE = "Apple M3, 8 GB unified memory"


def _git_sha() -> str:
    out = subprocess.run(  # noqa: S603
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        cwd=ML_ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    return out or "0000000"


def _validation_scores(
    model: Any, dataset: EvalDataset, held_out: list[Any], batch_size: int
) -> dict[str, float]:
    """Rank every block of the TRAIN corpus for each held-out TRAIN query."""
    titles = dataset.page_titles()
    blocks = dataset.blocks()
    keys = [b.key for b in blocks]
    texts = [passage_text(titles[b.page_key], " / ".join(b.heading_path), b.text) for b in blocks]
    mrr: list[float] = []
    ndcg: list[float] = []
    for query in held_out:
        scores = model.predict(
            [(query.text, t) for t in texts], batch_size=batch_size, show_progress_bar=False
        )
        ranking = [k for _, k in sorted(zip(scores.tolist(), keys, strict=True), reverse=True)]
        mrr.append(reciprocal_rank_at_k(ranking, query.relevant_blocks, 10))
        ndcg.append(ndcg_at_k(ranking, query.relevant_blocks, 10))
    return {"val_mrr@10": mean(mrr), "val_ndcg@10": mean(ndcg), "val_queries": float(len(held_out))}


def _train(model: Any, examples: list[Example], cfg: RerankerTrainConfig) -> list[float]:
    import torch
    from torch.optim import AdamW

    torch.manual_seed(cfg.seed)
    rng = random.Random(cfg.seed)  # noqa: S311
    net, tokenizer = model.model, model.tokenizer
    net.train()
    steps_per_epoch = -(-len(examples) // cfg.batch_size)
    total = steps_per_epoch * cfg.epochs
    warmup = int(total * cfg.warmup_ratio)
    optimizer = AdamW(net.parameters(), lr=cfg.learning_rate, weight_decay=cfg.weight_decay)
    loss_fn = torch.nn.BCEWithLogitsLoss()
    epoch_losses: list[float] = []
    step = 0
    for _ in range(cfg.epochs):
        order = list(range(len(examples)))
        rng.shuffle(order)
        running: list[float] = []
        for start in range(0, len(order), cfg.batch_size):
            batch = [examples[i] for i in order[start : start + cfg.batch_size]]
            encoded = tokenizer(
                [e.query for e in batch],
                [e.passage for e in batch],
                padding=True,
                truncation=True,
                max_length=cfg.max_length,
                return_tensors="pt",
            ).to(net.device)
            labels = torch.tensor([e.label for e in batch], dtype=torch.float32, device=net.device)
            logits = net(**encoded).logits.view(-1)
            loss = loss_fn(logits, labels)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            factor = (step + 1) / warmup if warmup and step < warmup else 1.0
            for group in optimizer.param_groups:
                group["lr"] = cfg.learning_rate * factor
            optimizer.step()
            optimizer.zero_grad()
            running.append(float(loss.item()))
            step += 1
        epoch_losses.append(mean(running))
    net.eval()
    return epoch_losses


def run(config_path: Path, reports_dir: Path, artifacts_root: Path) -> Path:
    from sentence_transformers import CrossEncoder

    cfg = load_config(config_path)
    train, evaluation = load_split("train"), load_split("eval")
    overlap = check_disjoint(train, evaluation)
    if overlap:
        raise SystemExit("train and eval splits overlap:\n" + "\n".join(overlap))
    target = artifacts_root / "reranking" / cfg.version
    if target.exists():
        raise SystemExit(f"artifact {target} exists; artifacts are immutable, bump the version")

    fit_queries, held_out = split_queries(list(train.queries), cfg.validation_every_nth_query)
    examples = build_examples(
        train,
        fit_queries,
        hard=cfg.hard_negatives_per_positive,
        random_count=cfg.random_negatives_per_positive,
        seed=cfg.seed,
    )
    model = CrossEncoder(
        cfg.base_model,
        revision=cfg.base_revision,
        device=cfg.device,
        max_length=cfg.max_length,
        local_files_only=True,
    )
    before = _validation_scores(model, train, held_out, 32)
    started = time.perf_counter()
    losses = _train(model, examples, cfg)
    seconds = time.perf_counter() - started
    after = _validation_scores(model, train, held_out, 32)

    target.mkdir(parents=True)
    model.save_pretrained(str(target))
    weights = max(target.glob("*.safetensors"), key=lambda p: p.stat().st_size)
    digest = hashlib.sha256(weights.read_bytes()).hexdigest()
    sha = _git_sha()
    metrics = {
        **{f"before_{k}": v for k, v in before.items()},
        **{f"after_{k}": v for k, v in after.items()},
        "final_epoch_loss": losses[-1],
    }
    artifact = ModelArtifact(
        name=cfg.name,
        version=cfg.version,
        task="reranking",
        base_model=f"{cfg.base_model}@{cfg.base_revision}",
        dataset_version=manifest_entry(train).version + "-train",
        metrics=metrics,
        created_at=datetime.now(UTC),
        git_sha=sha[:40],
        weights_sha256=digest,
    )
    (target / "artifact.json").write_text(artifact.model_dump_json(indent=1) + "\n")
    (target / "train_config.json").write_text(cfg.model_dump_json(indent=1) + "\n")
    (target / "training_summary.json").write_text(
        json.dumps(
            {
                "examples": len(examples),
                "fit_queries": len(fit_queries),
                "held_out_queries": len(held_out),
                "seconds": round(seconds, 1),
                "epoch_losses": [round(x, 4) for x in losses],
            },
            indent=1,
        )
        + "\n"
    )

    run_id = f"reranker-training-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{sha[:7]}"
    entry = manifest_entry(train)
    report = EvaluationReport(
        run_id=run_id,
        kind="reranker_training",
        created_at=datetime.now(UTC),
        title=f"Reranker fine-tuning {cfg.name} {cfg.version}",
        config=RunConfig(
            seed=cfg.seed,
            top_k=10,
            lexical_candidates=0,
            semantic_candidates=0,
            rrf_k=0,
            rerank_candidates=0,
            models=(
                ModelRef(
                    role="base", name=cfg.base_model, revision=cfg.base_revision, device=cfg.device
                ),
            ),
            notes={
                "train_dataset_sha256": entry.content_sha256,
                "fit_queries": str(len(fit_queries)),
                "held_out_queries": str(len(held_out)),
                "examples": str(len(examples)),
                "epoch_losses": ", ".join(f"{x:.4f}" for x in losses),
                **{f"before {k}": f"{v:.3f}" for k, v in before.items()},
                **{f"after {k}": f"{v:.3f}" for k, v in after.items()},
            },
        ),
        environment=Environment(
            hardware=HARDWARE,
            os="macOS",
            python=_python(),
            torch=_torch(),
            git_sha=sha,
            git_dirty=False,
        ),
        training=TrainingSummary(
            ran=True,
            status="completed",
            base_model=cfg.base_model,
            base_revision=cfg.base_revision,
            artifact_version=cfg.version,
            train_examples=len(examples),
            epochs=cfg.epochs,
            seconds=round(seconds, 1),
            final_loss=round(losses[-1], 4),
            config={k: str(v) for k, v in cfg.model_dump().items()},
        ),
        summary={
            "artifact": str(target.relative_to(ML_ROOT))
            if target.is_relative_to(ML_ROOT)
            else cfg.version,
            "val_ndcg@10_before": round(before["val_ndcg@10"], 4),
            "val_ndcg@10_after": round(after["val_ndcg@10"], 4),
        },
        limitations=(
            "Validation uses held-out TRAIN-split queries over the TRAIN corpus; "
            "the eval split is evaluated separately.",
        ),
    )
    out = reports_dir / run_id
    out.mkdir(parents=True)
    (out / "report.json").write_text(report.model_dump_json(indent=1) + "\n")
    (out / "report.md").write_text(render_markdown(report))
    print(json.dumps({"artifact": str(target), "report": str(out), "seconds": round(seconds, 1)}))
    return target


def _python() -> str:
    import platform

    return platform.python_version()


def _torch() -> str:
    import torch

    return torch.__version__


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=ML_ROOT / "training" / "reranker.config.json"
    )
    parser.add_argument("--reports-dir", type=Path, default=ML_ROOT / "evaluation" / "reports")
    parser.add_argument("--artifacts-root", type=Path, default=ML_ROOT / "artifacts")
    args = parser.parse_args()
    run(args.config, args.reports_dir, args.artifacts_root)


if __name__ == "__main__":
    main()
