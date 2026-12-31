# ruff: noqa: E501
"""Build ``ml/evaluation/datasets/workspace-eval/v1.0.0`` from the authored content.

uv run python -m devasya_ml.evaluation.corpus.build           # write files
uv run python -m devasya_ml.evaluation.corpus.build --check   # fail if files differ
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from devasya_ml.evaluation.corpus import business, engineering, extra, people, product, train
from devasya_ml.evaluation.corpus.dsl import build_queries
from devasya_ml.evaluation.dataset import (
    DATASET_NAME,
    DATASET_VERSION,
    EvalDataset,
    canonical_json,
    dataset_dir,
    default_evaluation_root,
    manifest_entry,
)
from devasya_ml.evaluation.validate import (
    check_disjoint,
    check_eval_coverage,
    validate_dataset,
)

EVAL_DESCRIPTION = (
    "SYNTHETIC evaluation workspace of a fictional robotics company (Lumora Robotics). "
    "No personal data, no real company information."
)
TRAIN_DESCRIPTION = (
    "SYNTHETIC training split (different pages and queries than the eval split) used only "
    "for reranker fine-tuning. No personal data."
)


def build_eval() -> EvalDataset:
    modules = (people, engineering, product, business)
    pages = tuple(p for m in modules for p in m.PAGES)
    queries = [q for m in (*modules, extra) for q in m.QUERIES]
    return EvalDataset(
        name=DATASET_NAME,
        version=DATASET_VERSION,
        split="eval",
        description=EVAL_DESCRIPTION,
        pages=pages,
        queries=build_queries(queries, "ev"),
    )


def build_train() -> EvalDataset:
    return EvalDataset(
        name=DATASET_NAME,
        version=DATASET_VERSION,
        split="train",
        description=TRAIN_DESCRIPTION,
        pages=tuple(train.PAGES),
        queries=build_queries(train.QUERIES, "tr"),
    )


def render(root: Path) -> dict[Path, bytes]:
    evaluation, training = build_eval(), build_train()
    problems = [
        *validate_dataset(evaluation),
        *check_eval_coverage(evaluation),
        *validate_dataset(training),
        *check_disjoint(training, evaluation),
    ]
    if problems:
        raise SystemExit("invalid dataset:\n" + "\n".join(f"- {p}" for p in problems))
    directory = dataset_dir(root)
    manifest = {
        "datasets": [
            json.loads(manifest_entry(d).model_dump_json()) for d in (evaluation, training)
        ]
    }
    return {
        directory / "eval.json": canonical_json(evaluation),
        directory / "train.json": canonical_json(training),
        directory / "manifest.json": (
            json.dumps(manifest, indent=1, sort_keys=True) + "\n"
        ).encode(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", type=Path, default=default_evaluation_root())
    args = parser.parse_args()
    files = render(args.root)
    if args.check:
        stale = [p.name for p, data in files.items() if not p.exists() or p.read_bytes() != data]
        if stale:
            print(f"out of date: {', '.join(stale)}", file=sys.stderr)
            raise SystemExit(1)
        return
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print(f"wrote {path} ({len(data)} bytes)")


if __name__ == "__main__":
    main()
