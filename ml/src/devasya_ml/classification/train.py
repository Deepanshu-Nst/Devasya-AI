"""Fine-tune the content-type classifier (encoder + mean pooling + linear head).

    uv run python -m devasya_ml.classification.train --config training/classifier.config.json

Loads the hash-checked, template-disjoint ``content-types`` v1 train and validation splits,
fine-tunes the pretrained encoder with cross-entropy (AdamW, separate head learning rate,
linear warm-up and decay, gradient clipping), evaluates validation macro-F1 after every epoch,
keeps the best epoch (checkpoint under ``ml/artifacts/_checkpoints/``) and stops after
``patience`` epochs without improvement. The best weights become the artifact
``ml/artifacts/classification/<version>/``; a ``classifier_training`` report is written.
The test and OOD splits are not read here (``classification.evaluate`` does that).
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devasya_ml.classification.dataset import DATASET_NAME, Example, load, manifest_sha256
from devasya_ml.classification.metrics import accuracy, macro_f1
from devasya_ml.classification.model import LABELS_FILE, WEIGHTS_FILE, build_module
from devasya_ml.classification.templates import LABELS
from devasya_ml.common.artifacts import ModelArtifact
from devasya_ml.evaluation.metrics import mean
from devasya_ml.evaluation.report import EvaluationReport, ModelRef, RunConfig, TrainingSummary
from devasya_ml.registry import sha256_file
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
from devasya_ml.training.config import ClassifierTrainConfig, load_classifier_config


def _batches(n: int, size: int, seed: int) -> list[list[int]]:
    order = list(range(n))
    random.Random(seed).shuffle(order)  # noqa: S311 - reproducible shuffling
    return [order[i : i + size] for i in range(0, n, size)]


def predict_labels(
    module: Any, tokenizer: Any, texts: list[str], cfg: ClassifierTrainConfig
) -> list[str]:
    import torch

    module.eval()
    out: list[str] = []
    with torch.inference_mode():
        for start in range(0, len(texts), 32):
            enc = tokenizer(
                texts[start : start + 32],
                padding=True,
                truncation=True,
                max_length=cfg.max_length,
                return_tensors="pt",
            )
            logits = module(enc["input_ids"].to(cfg.device), enc["attention_mask"].to(cfg.device))
            out += [LABELS[i] for i in logits.argmax(-1).tolist()]
    return out


def run(config_path: Path, reports_dir: Path, artifacts_root: Path) -> Path:
    import torch
    from safetensors.torch import save_file
    from transformers import AutoModel, AutoTokenizer

    cfg = load_classifier_config(config_path)
    target = artifacts_root / "classification" / cfg.version
    if target.exists():
        raise SystemExit(f"artifact {target} exists; artifacts are immutable, bump the version")
    train: list[Example] = load("train")
    val: list[Example] = load("validation")
    shared = {str(e.template_id) for e in train} & {str(e.template_id) for e in val}
    if shared:
        raise SystemExit(f"train and validation share templates: {sorted(shared)[:5]}")

    seed_everything(cfg.seed)
    tokenizer = AutoTokenizer.from_pretrained(
        cfg.base_model, revision=cfg.base_revision, local_files_only=True
    )
    encoder = AutoModel.from_pretrained(
        cfg.base_model, revision=cfg.base_revision, local_files_only=True
    )
    module = build_module(encoder, len(LABELS), cfg.dropout).to(cfg.device)
    label_index = {label: i for i, label in enumerate(LABELS)}

    head_params = list(module.head.parameters())
    head_ids = {id(p) for p in head_params}
    optimizer = torch.optim.AdamW(
        [
            {
                "params": [p for p in module.parameters() if id(p) not in head_ids],
                "lr": cfg.learning_rate,
            },
            {"params": head_params, "lr": cfg.head_learning_rate},
        ],
        weight_decay=cfg.weight_decay,
    )
    base_lrs = [cfg.learning_rate, cfg.head_learning_rate]
    steps_per_epoch = -(-len(train) // cfg.batch_size)
    total = steps_per_epoch * cfg.max_epochs
    warmup = int(total * cfg.warmup_ratio)
    loss_fn = torch.nn.CrossEntropyLoss()
    checkpoints = artifacts_root / "_checkpoints" / f"classification-{cfg.version}"
    checkpoints.mkdir(parents=True, exist_ok=True)

    val_texts, val_labels = [e.text for e in val], [e.label for e in val]
    history: list[dict[str, float]] = []
    best_f1, best_epoch, stale, step = -1.0, 0, 0, 0
    started = time.perf_counter()
    for epoch in range(1, cfg.max_epochs + 1):
        t0 = time.perf_counter()
        module.train()
        losses: list[float] = []
        for batch in _batches(len(train), cfg.batch_size, cfg.seed + epoch):
            items = [train[i] for i in batch]
            enc = tokenizer(
                [e.text for e in items],
                padding=True,
                truncation=True,
                max_length=cfg.max_length,
                return_tensors="pt",
            )
            labels = torch.tensor([label_index[e.label] for e in items], device=cfg.device)
            logits = module(enc["input_ids"].to(cfg.device), enc["attention_mask"].to(cfg.device))
            loss = loss_fn(logits, labels)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(module.parameters(), 1.0)
            if warmup and step < warmup:
                factor = (step + 1) / warmup
            else:
                factor = max(0.0, 1.0 - (step - warmup) / max(1, total - warmup))
            for group, base_lr in zip(optimizer.param_groups, base_lrs, strict=True):
                group["lr"] = base_lr * factor
            optimizer.step()
            optimizer.zero_grad()
            losses.append(float(loss.item()))
            step += 1
        predicted = predict_labels(module, tokenizer, val_texts, cfg)
        val_f1 = macro_f1(val_labels, predicted, LABELS)
        row = {
            "epoch": float(epoch),
            "train_loss": mean(losses),
            "val_macro_f1": val_f1,
            "val_accuracy": accuracy(val_labels, predicted),
            "seconds": time.perf_counter() - t0,
        }
        history.append(row)
        print(json.dumps({k: round(v, 4) for k, v in row.items()}), flush=True)
        state = {k: v.detach().cpu().contiguous() for k, v in module.state_dict().items()}
        save_file(state, str(checkpoints / "last.safetensors"))
        if val_f1 > best_f1:
            best_f1, best_epoch, stale = val_f1, epoch, 0
            save_file(state, str(checkpoints / "best.safetensors"))
        else:
            stale += 1
            if stale >= cfg.patience:
                print(json.dumps({"early_stop": epoch, "best_epoch": best_epoch}), flush=True)
                break
    seconds = time.perf_counter() - started

    target.mkdir(parents=True)
    shutil.copyfile(checkpoints / "best.safetensors", target / WEIGHTS_FILE)
    encoder.config.save_pretrained(str(target))
    tokenizer.save_pretrained(str(target))
    dump_json(
        target / LABELS_FILE,
        {"labels": list(LABELS), "max_length": cfg.max_length, "pooling": cfg.pooling},
    )
    sha = git_sha()
    best_row = history[best_epoch - 1]
    artifact = ModelArtifact(
        name=cfg.name,
        version=cfg.version,
        task="classification",
        base_model=f"{cfg.base_model}@{cfg.base_revision}",
        dataset_version=f"{DATASET_NAME}-{cfg.dataset_version}",
        metrics={
            "val_macro_f1": best_row["val_macro_f1"],
            "val_accuracy": best_row["val_accuracy"],
            "best_epoch": float(best_epoch),
            "epochs_run": float(len(history)),
            "train_examples": float(len(train)),
        },
        created_at=datetime.now(UTC),
        git_sha=sha[:40],
        weights_sha256=sha256_file(target / WEIGHTS_FILE),
    )
    (target / "artifact.json").write_text(artifact.model_dump_json(indent=1) + "\n")
    (target / "train_config.json").write_text(cfg.model_dump_json(indent=1) + "\n")
    dump_json(
        target / "training_summary.json",
        {
            "history": [{k: round(v, 4) for k, v in r.items()} for r in history],
            "best_epoch": best_epoch,
            "seconds": round(seconds, 1),
            "dataset_manifest_sha256": manifest_sha256(),
        },
    )
    report = EvaluationReport(
        run_id=run_id("classifier-training", sha),
        kind="classifier_training",
        created_at=datetime.now(UTC),
        title=f"Content-type classifier fine-tuning {cfg.name} {cfg.version}",
        config=RunConfig(
            seed=cfg.seed,
            top_k=0,
            k_values=(),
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
                "dataset": f"{DATASET_NAME} v{cfg.dataset_version} (synthetic, template-disjoint)",
                "dataset_manifest_sha256": manifest_sha256(),
                "train_examples": str(len(train)),
                "validation_examples": str(len(val)),
                "architecture": "encoder + mean pooling + dropout + linear head, cross-entropy",
                "best_epoch": str(best_epoch),
            },
        ),
        environment=environment(sha),
        training=TrainingSummary(
            ran=True,
            status="completed" if len(history) == cfg.max_epochs else "early_stopped",
            base_model=cfg.base_model,
            base_revision=cfg.base_revision,
            artifact_version=cfg.version,
            train_examples=len(train),
            epochs=len(history),
            seconds=round(seconds, 1),
            final_loss=round(history[-1]["train_loss"], 4),
            config={k: str(v) for k, v in cfg.model_dump().items()},
        ),
        summary={
            "artifact": f"artifacts/classification/{cfg.version}",
            "best_epoch": best_epoch,
            "val_macro_f1": round(best_row["val_macro_f1"], 4),
            "val_accuracy": round(best_row["val_accuracy"], 4),
        },
        details={
            "per_epoch": {
                f"epoch {int(r['epoch'])}": {k: round(v, 4) for k, v in r.items() if k != "epoch"}
                for r in history
            }
        },
        limitations=(
            "Synthetic template data; validation templates are disjoint from training "
            "templates but share slot vocabularies.",
        ),
    )
    out = write_report(report, reports_dir)
    print(json.dumps({"artifact": str(target), "report": str(out), "seconds": round(seconds, 1)}))
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=ML_ROOT / "training" / "classifier.config.json"
    )
    parser.add_argument("--reports-dir", type=Path, default=REPORTS_DIR)
    parser.add_argument("--artifacts-root", type=Path, default=ARTIFACTS_DIR)
    args = parser.parse_args()
    run(args.config, args.reports_dir, args.artifacts_root)


if __name__ == "__main__":
    main()
