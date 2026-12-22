"""Evaluate the content-type classifier against baselines on the test and OOD sets.

    uv run python -m devasya_ml.classification.evaluate --artifact artifacts/classification/0.1.0

Systems: majority class (from the train split), TF-IDF (word 1-2 grams) + logistic
regression (C chosen on validation macro-F1), and the fine-tuned Transformer artifact
(verified through the registry). Sets: ``test`` (synthetic, templates never seen in
training or model selection) and ``ood`` (rule-labelled Lumora workspace pages). Metrics:
accuracy, macro-F1 (over labels present in the set), per-class P/R/F1, confusion matrix,
expected calibration error, and inference latency of the fine-tuned model (single text and
batched). Writes a ``classifier`` report.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devasya_ml._device import DeviceChoice
from devasya_ml.classification.dataset import (
    DATASET_NAME,
    DATASET_VERSION,
    Example,
    load,
    manifest_sha256,
)
from devasya_ml.classification.metrics import summarize
from devasya_ml.classification.model import ContentTypeClassifier
from devasya_ml.classification.templates import LABELS
from devasya_ml.evaluation.latency import summarize_latency
from devasya_ml.evaluation.report import EvaluationReport, ModelRef, RunConfig
from devasya_ml.training.common import (
    ML_ROOT,
    REPORTS_DIR,
    environment,
    git_sha,
    run_id,
    write_report,
)

SETS = ("test", "ood")
LR_C = (0.1, 1.0, 10.0, 100.0)


class Baselines:
    """Majority class and TF-IDF + logistic regression, fitted on the train split."""

    def __init__(self, train: list[Example], val: list[Example], seed: int) -> None:
        from collections import Counter

        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression

        from devasya_ml.classification.metrics import macro_f1

        self.majority = Counter(e.label for e in train).most_common(1)[0][0]
        self.majority_share = Counter(e.label for e in train)[self.majority] / len(train)
        self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)
        x_train = self.vectorizer.fit_transform([e.text for e in train])
        x_val = self.vectorizer.transform([e.text for e in val])
        y_train = [e.label for e in train]
        best: tuple[float, float, Any] | None = None
        self.c_scores: dict[str, float] = {}
        # scikit-learn >= 1.10 prefers alpha = 1 / C; both give the same model.
        uses_alpha = "alpha" in LogisticRegression().get_params()
        for c in LR_C:
            strength = {"alpha": 1 / c} if uses_alpha else {"C": c}
            model = LogisticRegression(max_iter=2000, random_state=seed, **strength)
            model.fit(x_train, y_train)
            f1 = macro_f1([e.label for e in val], list(model.predict(x_val)), LABELS)
            self.c_scores[str(c)] = f1
            if best is None or f1 > best[0]:
                best = (f1, c, model)
        assert best is not None
        self.c, self.lr = best[1], best[2]

    def predict_majority(self, texts: list[str]) -> tuple[list[str], list[float]]:
        return [self.majority] * len(texts), [self.majority_share] * len(texts)

    def predict_lr(self, texts: list[str]) -> tuple[list[str], list[float]]:
        probs = self.lr.predict_proba(self.vectorizer.transform(texts))
        classes = list(self.lr.classes_)
        labels = [classes[int(row.argmax())] for row in probs]
        return labels, [float(row.max()) for row in probs]


def _round(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, dict):
        return {k: _round(v) for k, v in value.items()}
    return value


def latency(classifier: ContentTypeClassifier, texts: list[str]) -> dict[str, Any]:
    classifier.predict(texts[:4])  # warm-up
    single: list[float] = []
    for text in texts[:100]:
        t0 = time.perf_counter()
        classifier.predict([text])
        single.append((time.perf_counter() - t0) * 1000)
    t0 = time.perf_counter()
    classifier.predict(texts)
    batch_seconds = time.perf_counter() - t0
    return {
        "single_text_ms": summarize_latency(single).model_dump(),
        "batched_texts_per_second": round(len(texts) / batch_seconds, 1),
        "batched_texts": len(texts),
        "device": classifier.device,
    }


def evaluate(artifact_dir: Path, *, device: DeviceChoice, seed: int, reports_dir: Path) -> Path:
    classifier = ContentTypeClassifier(artifact_dir, device=device, batch_size=32)
    classifier.load()
    record = classifier.record
    assert record is not None
    train, val = load("train"), load("validation")
    sets = {name: load(name) for name in SETS}  # type: ignore[arg-type]
    if {e.template_id for e in train} & {e.template_id for e in sets["test"]}:
        raise SystemExit("test templates overlap the train templates")
    baselines = Baselines(train, val, seed)

    results: dict[str, dict[str, Any]] = {}
    for set_name, examples in sets.items():
        texts, truth = [e.text for e in examples], [e.label for e in examples]
        preds = classifier.predict(texts)
        systems = {
            "majority": baselines.predict_majority(texts),
            "tfidf_logreg": baselines.predict_lr(texts),
            "transformer": ([p.label for p in preds], [p.confidence for p in preds]),
        }
        results[set_name] = {
            name: _round(summarize(truth, labels, conf, LABELS))
            for name, (labels, conf) in systems.items()
        }
    lat = latency(classifier, [e.text for e in sets["test"]])

    headline: dict[str, float | str] = {}
    for set_name in SETS:
        for system in ("majority", "tfidf_logreg", "transformer"):
            row = results[set_name][system]
            headline[f"{set_name}_{system}_macro_f1"] = row["macro_f1"]
            headline[f"{set_name}_{system}_accuracy"] = row["accuracy"]
    headline["test_transformer_ece"] = results["test"]["transformer"]["ece"]
    headline["latency_single_p50_ms"] = lat["single_text_ms"]["p50_ms"]
    headline["latency_single_p95_ms"] = lat["single_text_ms"]["p95_ms"]

    details: dict[str, Any] = {
        "overall": {
            f"{s}/{name}": {
                k: row[k] for k in ("examples", "accuracy", "macro_f1", "ece", "mean_confidence")
            }
            for s in SETS
            for name, row in results[s].items()
        },
        "per_class_transformer_test": results["test"]["transformer"]["per_class"],
        "per_class_tfidf_logreg_test": results["test"]["tfidf_logreg"]["per_class"],
        "per_class_transformer_ood": {
            k: v for k, v in results["ood"]["transformer"]["per_class"].items() if v["support"]
        },
        "confusion_transformer_test": results["test"]["transformer"]["confusion"],
        "confusion_tfidf_logreg_test": results["test"]["tfidf_logreg"]["confusion"],
        "confusion_transformer_ood": {
            k: v for k, v in results["ood"]["transformer"]["confusion"].items() if any(v.values())
        },
        "latency": lat,
        "tfidf_logreg_c_by_val_macro_f1": _round(baselines.c_scores),
        "set_sizes": {s: len(v) for s, v in sets.items()},
    }
    t, o = results["test"], results["ood"]
    sha = git_sha()
    report = EvaluationReport(
        run_id=run_id("classifier", sha),
        kind="classifier",
        created_at=datetime.now(UTC),
        title=f"Content-type classifier {record.model_key}: test and OOD evaluation",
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
                "dataset": f"{DATASET_NAME} v{DATASET_VERSION} (synthetic)",
                "dataset_manifest_sha256": manifest_sha256(),
                "base_model": str(record.base_model),
                "test": f"{len(sets['test'])} synthetic examples from templates unseen in training",
                "ood": f"{len(sets['ood'])} Lumora workspace pages labelled by title rules",
                "tfidf_logreg": f"word 1-2 grams, min_df 2, C={baselines.c} (picked on validation)",
                "macro_f1": "mean F1 over the labels present in the set",
            },
        ),
        environment=environment(sha),
        summary=headline,
        details=details,
        conclusions=(
            f"Test (unseen templates): transformer macro-F1 {t['transformer']['macro_f1']:.3f} vs "
            f"TF-IDF+LR {t['tfidf_logreg']['macro_f1']:.3f} vs majority "
            f"{t['majority']['macro_f1']:.3f}.",
            f"OOD (workspace pages): transformer macro-F1 {o['transformer']['macro_f1']:.3f}, "
            f"accuracy {o['transformer']['accuracy']:.3f} vs TF-IDF+LR "
            f"{o['tfidf_logreg']['macro_f1']:.3f} / {o['tfidf_logreg']['accuracy']:.3f}.",
            f"Calibration: transformer ECE {t['transformer']['ece']:.3f} on test, "
            f"{o['transformer']['ece']:.3f} on OOD.",
        ),
        limitations=(
            "Training, validation and test data are synthetic templates written for this "
            "repository; real workspace pages are more varied.",
            "The OOD set is small (44 pages) and imbalanced (33 reference pages), labelled by "
            "title rules rather than by people; no question or idea pages exist in it.",
            "Labels are not mutually exclusive in reality (meeting notes contain decisions); "
            "the classifier predicts one dominant type per text.",
        ),
    )
    out = write_report(report, reports_dir)
    print(json.dumps({"report": str(out), **headline}))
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
