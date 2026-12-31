"""Counterfactual name-substitution fairness evaluation of the content-type classifier.

    uv run python -m devasya_ml.fairness.evaluate --artifact artifacts/classification/0.1.0

Every test example that mentions people is rewritten once per name-origin group
(``counterfactual_texts``): only the person names change. The content type does not depend
on names, so a fair model gives the same prediction for all versions. Metrics per group:
accuracy, macro-F1 and mean confidence over that group's versions; across groups: max gap of
each, prediction flip rate (share of examples whose label differs between any two versions)
and the mean per-example confidence range. The TF-IDF + logistic regression baseline is
measured the same way for comparison. Names are synthetic; no attribute of any real person
is inferred. Writes a ``fairness`` report.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devasya_ml._device import DeviceChoice
from devasya_ml.classification.dataset import DATASET_NAME, DATASET_VERSION, load, manifest_sha256
from devasya_ml.classification.metrics import accuracy, macro_f1
from devasya_ml.classification.templates import LABELS
from devasya_ml.evaluation.report import EvaluationReport, ModelRef, RunConfig
from devasya_ml.fairness.counterfactual import counterfactual_texts, flip_rate, group_gaps
from devasya_ml.fairness.names import GROUPS, NAME_GROUPS
from devasya_ml.training.common import (
    ML_ROOT,
    REPORTS_DIR,
    environment,
    git_sha,
    run_id,
    write_report,
)

Predictor = Callable[[list[str]], tuple[list[str], list[float]]]


def counterfactual_metrics(
    truth: Sequence[str],
    versions: Sequence[dict[str, str]],
    predict: Predictor,
    groups: Sequence[str] = GROUPS,
) -> dict[str, Any]:
    """Per-group metrics and cross-group gaps for one predictor."""
    per_group: dict[str, dict[str, float]] = {}
    labels_by_group: dict[str, list[str]] = {}
    conf_by_group: dict[str, list[float]] = {}
    for group in groups:
        labels, conf = predict([v[group] for v in versions])
        labels_by_group[group], conf_by_group[group] = labels, conf
        per_group[group] = {
            "accuracy": accuracy(truth, labels),
            "macro_f1": macro_f1(truth, labels, LABELS),
            "mean_confidence": sum(conf) / len(conf),
        }
    rows = [[labels_by_group[g][i] for g in groups] for i in range(len(truth))]
    ranges = [
        max(conf_by_group[g][i] for g in groups) - min(conf_by_group[g][i] for g in groups)
        for i in range(len(truth))
    ]
    gaps = group_gaps(per_group)
    return {
        "per_group": per_group,
        "max_gap": gaps,
        "flip_rate": flip_rate(rows),
        "flipped_examples": sum(len(set(r)) > 1 for r in rows),
        "mean_confidence_range": sum(ranges) / len(ranges),
        "max_confidence_range": max(ranges),
    }


def _round(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {k: _round(v) for k, v in value.items()}
    return value


def evaluate(artifact_dir: Path, *, device: DeviceChoice, seed: int, reports_dir: Path) -> Path:
    from devasya_ml.classification.evaluate import Baselines
    from devasya_ml.classification.model import ContentTypeClassifier

    classifier = ContentTypeClassifier(artifact_dir, device=device, batch_size=32)
    classifier.load()
    record = classifier.record
    assert record is not None
    test = [e for e in load("test") if e.people]
    truth = [e.label for e in test]
    versions = [counterfactual_texts(e.text, e.people, seed=0) for e in test]
    for e, v in zip(test, versions, strict=True):
        if any(name in v[g] for name in e.people for g in GROUPS if g != e.name_group):
            raise SystemExit(f"{e.id}: a name survived substitution")

    def transformer(texts: list[str]) -> tuple[list[str], list[float]]:
        preds = classifier.predict(texts)
        return [p.label for p in preds], [p.confidence for p in preds]

    baselines = Baselines(load("train"), load("validation"), seed)
    systems = {
        "transformer": counterfactual_metrics(truth, versions, transformer),
        "tfidf_logreg": counterfactual_metrics(truth, versions, baselines.predict_lr),
    }
    original_labels, _ = transformer([e.text for e in test])
    observed: dict[str, dict[str, float]] = {}
    for group in GROUPS:
        idx = [i for i, e in enumerate(test) if e.name_group == group]
        observed[group] = {
            "examples": float(len(idx)),
            "accuracy": accuracy([truth[i] for i in idx], [original_labels[i] for i in idx]),
        }
    t = systems["transformer"]
    sha = git_sha()
    summary: dict[str, float | str] = {
        "examples": len(test),
        "groups": len(GROUPS),
        "transformer_flip_rate": round(t["flip_rate"], 4),
        "transformer_max_accuracy_gap": round(t["max_gap"]["accuracy"], 4),
        "transformer_max_macro_f1_gap": round(t["max_gap"]["macro_f1"], 4),
        "transformer_max_mean_confidence_gap": round(t["max_gap"]["mean_confidence"], 4),
        "transformer_mean_confidence_range": round(t["mean_confidence_range"], 4),
        "tfidf_logreg_flip_rate": round(systems["tfidf_logreg"]["flip_rate"], 4),
        "tfidf_logreg_max_accuracy_gap": round(systems["tfidf_logreg"]["max_gap"]["accuracy"], 4),
    }
    report = EvaluationReport(
        run_id=run_id("fairness", sha),
        kind="fairness",
        created_at=datetime.now(UTC),
        title=f"Counterfactual name-substitution fairness: {record.model_key}",
        config=RunConfig(
            seed=seed,
            top_k=0,
            k_values=(),
            lexical_candidates=0,
            semantic_candidates=0,
            rrf_k=0,
            rerank_candidates=0,
            models=(
                ModelRef(
                    role="classifier",
                    name=str(record.model_key),
                    revision=(record.sha256 or "")[:40],
                    device=classifier.device,
                ),
            ),
            notes={
                "dataset": f"{DATASET_NAME} v{DATASET_VERSION} test split, examples with names",
                "dataset_manifest_sha256": manifest_sha256(),
                "groups": ", ".join(f"{g} ({NAME_GROUPS[g].label})" for g in GROUPS),
                "method": "same text, person names swapped into each group (index-aligned)",
            },
        ),
        environment=environment(sha),
        summary=summary,
        details={
            "transformer_per_group": _round(t["per_group"]),
            "transformer_max_gap": _round(t["max_gap"]),
            "tfidf_logreg_per_group": _round(systems["tfidf_logreg"]["per_group"]),
            "tfidf_logreg_max_gap": _round(systems["tfidf_logreg"]["max_gap"]),
            "flips": {
                name: {
                    "flip_rate": round(s["flip_rate"], 4),
                    "flipped_examples": s["flipped_examples"],
                    "mean_confidence_range": round(s["mean_confidence_range"], 4),
                    "max_confidence_range": round(s["max_confidence_range"], 4),
                }
                for name, s in systems.items()
            },
            "transformer_accuracy_by_original_group": _round(observed),
        },
        conclusions=(
            f"Transformer: {t['flipped_examples']} of {len(test)} examples "
            f"({t['flip_rate']:.1%}) change label when only the names change; max accuracy "
            f"gap between groups {t['max_gap']['accuracy']:.3f}, max mean-confidence gap "
            f"{t['max_gap']['mean_confidence']:.3f}.",
        ),
        limitations=(
            "Names are synthetic lists of six name-origin groups; they stand for names, not "
            "for any person's identity. Other names or groups may behave differently.",
            "Only the classifier is evaluated here; the counterfactual helpers are reusable "
            "for person-entity extraction (devasya_ml.fairness.counterfactual_texts).",
            "Synthetic template texts; the test set has a few hundred examples, so small gaps "
            "are within noise.",
        ),
    )
    out = write_report(report, reports_dir)
    print(json.dumps({"report": str(out), **summary}))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--artifact", type=Path, default=ML_ROOT / "artifacts" / "classification" / "0.1.0"
    )
    parser.add_argument("--device", default="cpu", choices=["cpu", "mps", "cuda", "auto"])
    parser.add_argument("--seed", type=int, default=1234)
    parser.add_argument("--reports-dir", type=Path, default=REPORTS_DIR)
    args = parser.parse_args()
    evaluate(args.artifact, device=args.device, seed=args.seed, reports_dir=args.reports_dir)


if __name__ == "__main__":
    main()
