"""Fine-tune the Bi-Encoder (bge-small-en-v1.5) with a contrastive loss on the TRAIN split.

    uv run python -m devasya_ml.training.embeddings --config training/embeddings.config.json

Objective: MultipleNegativesRankingLoss (InfoNCE): for a batch of (query, positive, hard
negative) triples, cross-entropy over ``scale * cos(query, passage)`` where every other
positive and every hard negative in the batch is a negative. Batches never hold two pairs
from the same page (no in-batch false negatives, see ``embedding_data.make_batches``).

Data: TRAIN queries plus synthetic heading / keyword queries generated from TRAIN pages
(``embedding_data.build_pairs``); the TRAIN split is hash-checked against its manifest and
must be disjoint from the eval split. Every n-th TRAIN query is held out for validation
(dense retrieval over the TRAIN corpus); the epoch with the best validation nDCG@10 is kept.
The artifact goes to ``ml/artifacts/embeddings/<version>/`` (``artifact.json`` +
``train_config.json`` + ``training_summary.json``) and an ``embedding_training`` report to
``ml/evaluation/reports/``. Compare against the base model on the eval split with
``python -m devasya_ml.training.embeddings_eval``.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devasya_ml.common.artifacts import ModelArtifact
from devasya_ml.evaluation.dataset import EvalDataset, EvalQuery, load_split, manifest_entry
from devasya_ml.evaluation.metrics import mean
from devasya_ml.evaluation.report import (
    DatasetRef,
    EvaluationReport,
    ModelRef,
    RunConfig,
    TrainingSummary,
)
from devasya_ml.evaluation.validate import check_disjoint
from devasya_ml.registry import primary_weights, sha256_file
from devasya_ml.training.common import (
    ARTIFACTS_DIR,
    ML_ROOT,
    REPORTS_DIR,
    dump_json,
    environment,
    git_sha,
    run_id,
    seed_everything,
    write_report,
)
from devasya_ml.training.config import EmbeddingTrainConfig, load_embedding_config
from devasya_ml.training.data import split_queries
from devasya_ml.training.dense import evaluate_dense
from devasya_ml.training.embedding_data import Pair, build_pairs, make_batches

VAL_METRICS = ("ndcg@10", "mrr@10", "recall@10")


def _encoders(model: Any, instruction: str) -> tuple[Any, Any]:
    def docs(texts: list[str]) -> Any:
        return model.encode(
            list(texts), batch_size=32, normalize_embeddings=True, show_progress_bar=False
        )

    def query(texts: list[str]) -> Any:
        return model.encode(
            [instruction + t for t in texts],
            batch_size=32,
            normalize_embeddings=True,
            show_progress_bar=False,
        )

    return docs, query


def validate(
    model: Any, dataset: EvalDataset, held_out: list[EvalQuery], instruction: str
) -> dict[str, float]:
    model.eval()
    docs, query = _encoders(model, instruction)
    run = evaluate_dense(dataset, held_out, encode_documents=docs, encode_query=query)
    return {f"val_{k}": run.overall[k] for k in VAL_METRICS}


def _train_epoch(
    model: Any,
    pairs: list[Pair],
    batches: list[list[int]],
    optimizer: Any,
    cfg: EmbeddingTrainConfig,
    step: int,
    total_steps: int,
) -> tuple[float, int]:
    import torch
    import torch.nn.functional as F  # noqa: N812

    model.train()
    device = model.device
    warmup = int(total_steps * cfg.warmup_ratio)

    def embed(texts: list[str]) -> torch.Tensor:
        prep = getattr(model, "preprocess", None) or model.tokenize
        features = prep(texts)
        features = {k: v.to(device) if hasattr(v, "to") else v for k, v in features.items()}
        out: torch.Tensor = model(features)["sentence_embedding"]
        return F.normalize(out, dim=-1)

    losses: list[float] = []
    for batch in batches:
        items = [pairs[i] for i in batch]
        queries = embed([cfg.query_instruction + p.query for p in items])
        passages = [p.positive for p in items] + [n for p in items for n in p.negatives]
        docs = embed(passages)
        logits = cfg.scale * queries @ docs.T
        labels = torch.arange(len(items), device=device)
        loss = F.cross_entropy(logits, labels)
        loss.backward()  # type: ignore[no-untyped-call]
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        factor = (step + 1) / warmup if warmup and step < warmup else 1.0
        # linear decay to 10% after warm-up
        if step >= warmup and total_steps > warmup:
            factor = 1.0 - 0.9 * (step - warmup) / (total_steps - warmup)
        for group in optimizer.param_groups:
            group["lr"] = cfg.learning_rate * factor
        optimizer.step()
        optimizer.zero_grad()
        losses.append(float(loss.item()))
        step += 1
    model.eval()
    return mean(losses), step


def run(config_path: Path, reports_dir: Path, artifacts_root: Path) -> Path:
    import torch
    from sentence_transformers import SentenceTransformer

    cfg = load_embedding_config(config_path)
    train, evaluation = load_split("train"), load_split("eval")
    overlap = check_disjoint(train, evaluation)
    if overlap:
        raise SystemExit("train and eval splits overlap:\n" + "\n".join(overlap))
    target = artifacts_root / "embeddings" / cfg.version
    if target.exists():
        raise SystemExit(f"artifact {target} exists; artifacts are immutable, bump the version")

    seed_everything(cfg.seed)
    fit_queries, held_out = split_queries(list(train.queries), cfg.validation_every_nth_query)
    pairs = build_pairs(
        train,
        fit_queries,
        hard=cfg.hard_negatives_per_pair,
        heading_queries=cfg.synthetic_heading_queries,
        keyword_queries=cfg.synthetic_keyword_queries,
        keyword_terms=cfg.keyword_query_terms,
        exclude_texts=frozenset(q.text for q in held_out),
    )
    eval_texts = {b.text for b in evaluation.blocks()} | {q.text for q in evaluation.queries}
    leaked = [p.query_id for p in pairs if p.query in eval_texts or p.positive in eval_texts]
    if leaked:
        raise SystemExit(f"training pairs overlap the eval split: {leaked[:5]}")
    kinds: dict[str, int] = {}
    for pair in pairs:
        kinds[pair.kind] = kinds.get(pair.kind, 0) + 1

    model = SentenceTransformer(
        cfg.base_model, revision=cfg.base_revision, device=cfg.device, local_files_only=True
    )
    model.max_seq_length = cfg.max_seq_length
    dims = (
        model.get_embedding_dimension()
        if hasattr(model, "get_embedding_dimension")
        else model.get_sentence_embedding_dimension()
    )
    if dims != cfg.dimensions:
        raise SystemExit(f"base model has {dims} dimensions, expected {cfg.dimensions}")
    before = validate(model, train, held_out, cfg.query_instruction)
    print(json.dumps({"epoch": 0, **before}), flush=True)

    optimizer = torch.optim.AdamW(
        model.parameters(), lr=cfg.learning_rate, weight_decay=cfg.weight_decay
    )
    epoch_batches = [make_batches(pairs, cfg.batch_size, cfg.seed + e) for e in range(cfg.epochs)]
    total_steps = sum(len(b) for b in epoch_batches)
    history: list[dict[str, float]] = []
    best: tuple[float, int, dict[str, Any]] | None = None
    step = 0
    started = time.perf_counter()
    for epoch, batches in enumerate(epoch_batches, start=1):
        t0 = time.perf_counter()
        loss, step = _train_epoch(model, pairs, batches, optimizer, cfg, step, total_steps)
        val = validate(model, train, held_out, cfg.query_instruction)
        row = {"epoch": float(epoch), "loss": loss, **val, "seconds": time.perf_counter() - t0}
        history.append(row)
        print(json.dumps({k: round(v, 4) for k, v in row.items()}), flush=True)
        if best is None or val["val_ndcg@10"] > best[0]:
            state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best = (val["val_ndcg@10"], epoch, state)
    seconds = time.perf_counter() - started
    assert best is not None
    model.load_state_dict(best[2])
    best_epoch = best[1]
    after = {k: v for k, v in history[best_epoch - 1].items() if k.startswith("val_")}

    target.mkdir(parents=True)
    model.save(str(target))
    weights = primary_weights(target)
    if weights is None:
        raise SystemExit("no weights written")
    sha = git_sha()
    metrics = {
        **{f"before_{k}": v for k, v in before.items()},
        **{f"after_{k}": v for k, v in after.items()},
        "best_epoch": float(best_epoch),
        "final_epoch_loss": history[-1]["loss"],
        "dimensions": float(cfg.dimensions),
        "train_pairs": float(len(pairs)),
    }
    entry = manifest_entry(train)
    artifact = ModelArtifact(
        name=cfg.name,
        version=cfg.version,
        task="embeddings",
        base_model=f"{cfg.base_model}@{cfg.base_revision}",
        dataset_version=entry.version + "-train",
        metrics=metrics,
        created_at=datetime.now(UTC),
        git_sha=sha[:40],
        weights_sha256=sha256_file(weights),
    )
    (target / "artifact.json").write_text(artifact.model_dump_json(indent=1) + "\n")
    (target / "train_config.json").write_text(cfg.model_dump_json(indent=1) + "\n")
    summary_payload = {
        "pairs": len(pairs),
        "pairs_by_kind": kinds,
        "fit_queries": len(fit_queries),
        "held_out_queries": len(held_out),
        "batches_per_epoch": [len(b) for b in epoch_batches],
        "seconds": round(seconds, 1),
        "history": [{k: round(v, 4) for k, v in row.items()} for row in history],
        "best_epoch": best_epoch,
        "train_dataset_sha256": entry.content_sha256,
    }
    dump_json(target / "training_summary.json", summary_payload)

    rid = run_id("embedding-training", sha)
    report = EvaluationReport(
        run_id=rid,
        kind="embedding_training",
        created_at=datetime.now(UTC),
        title=f"Embedding fine-tuning {cfg.name} {cfg.version}",
        dataset=DatasetRef(
            name=train.name,
            version=train.version,
            split="train",
            content_sha256=entry.content_sha256,
            num_queries=len(train.queries),
            num_pages=len(train.pages),
            num_blocks=len(train.blocks()),
        ),
        config=RunConfig(
            seed=cfg.seed,
            top_k=10,
            lexical_candidates=0,
            semantic_candidates=0,
            rrf_k=0,
            rerank_candidates=0,
            models=(
                ModelRef(
                    role="base",
                    name=cfg.base_model,
                    revision=cfg.base_revision,
                    dimensions=cfg.dimensions,
                    device=cfg.device,
                ),
            ),
            notes={
                "objective": "MultipleNegativesRankingLoss (in-batch + mined hard negatives)",
                "pairs": f"{len(pairs)} ({', '.join(f'{k} {v}' for k, v in kinds.items())})",
                "fit_queries": str(len(fit_queries)),
                "held_out_queries": str(len(held_out)),
                "best_epoch": str(best_epoch),
            },
        ),
        environment=environment(sha),
        training=TrainingSummary(
            ran=True,
            status="completed",
            base_model=cfg.base_model,
            base_revision=cfg.base_revision,
            artifact_version=cfg.version,
            train_examples=len(pairs),
            epochs=cfg.epochs,
            seconds=round(seconds, 1),
            final_loss=round(history[-1]["loss"], 4),
            config={k: str(v) for k, v in cfg.model_dump().items()},
        ),
        summary={
            "artifact": f"artifacts/embeddings/{cfg.version}",
            **{f"{k}_before": round(v, 4) for k, v in before.items()},
            **{f"{k}_after": round(v, 4) for k, v in after.items()},
        },
        details={
            "per_epoch": {
                f"epoch {int(r['epoch'])}": {k: round(v, 4) for k, v in r.items() if k != "epoch"}
                for r in history
            },
            "pairs_by_kind": kinds,
        },
        limitations=(
            "Validation uses held-out TRAIN-split queries over the TRAIN corpus (13 pages); "
            "the eval split is evaluated separately (embeddings_eval).",
            "Synthetic heading/keyword queries are generated from TRAIN pages by rule, "
            "not written by people.",
        ),
    )
    out = write_report(report, reports_dir)
    print(json.dumps({"artifact": str(target), "report": str(out), "seconds": round(seconds, 1)}))
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=ML_ROOT / "training" / "embeddings.config.json"
    )
    parser.add_argument("--reports-dir", type=Path, default=REPORTS_DIR)
    parser.add_argument("--artifacts-root", type=Path, default=ARTIFACTS_DIR)
    args = parser.parse_args()
    run(args.config, args.reports_dir, args.artifacts_root)


if __name__ == "__main__":
    main()
