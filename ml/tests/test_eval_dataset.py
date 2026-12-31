# ruff: noqa: E501
"""Dataset validator and the committed ``workspace-eval`` v1.0.0 files."""

from collections import Counter
from typing import Any

import pytest

from devasya_ml.evaluation.corpus.build import build_eval, build_train
from devasya_ml.evaluation.corpus.dsl import Q, build_queries, page
from devasya_ml.evaluation.dataset import (
    EvalDataset,
    canonical_json,
    dataset_dir,
    default_evaluation_root,
    load_manifest,
    load_split,
    manifest_entry,
)
from devasya_ml.evaluation.validate import (
    check_disjoint,
    check_eval_coverage,
    validate_dataset,
)


def tiny(**query_overrides: Any) -> EvalDataset:
    pages = (
        page(
            "p-one",
            "Page one",
            "x",
            "# Heading\nThe quick brown fox. {fox}\n- item {item}\n  - nested {sub}",
        ),
        page("p-two", "Page two", "x", "Another page about dogs. {dog}"),
    )
    queries = build_queries(
        [Q("keyword", "quick fox", "p-one.fox:2"), Q("no_answer", "unrelated thing")], "ev"
    )
    if query_overrides:
        queries = (queries[0].model_copy(update=query_overrides), queries[1])
    return EvalDataset(
        name="tiny", version="1.0.0", split="eval", description="t", pages=pages, queries=queries
    )


def test_dsl_structure() -> None:
    p = page(
        "pg",
        "T",
        "a",
        "# One\n## Two\ntext\n- a {a}\n  - b {b}\n    - c {c}\n| h1 | h2 |\n| v1 | v2 | {tbl}\n# Next\nz",
    )
    by_key = {b.key: b for b in p.blocks}
    assert by_key["pg.b"].parent_key == "pg.a" and by_key["pg.b"].depth == 1
    assert by_key["pg.c"].parent_key == "pg.b" and by_key["pg.c"].depth == 2
    assert by_key["pg.tbl"].text == "h1 | h2\nv1 | v2"
    assert by_key["pg.tbl"].heading_path == ("One", "Two")
    assert (
        next(b for b in p.blocks if b.text == "Next").heading_path == ()
    )  # "# Next" closes the previous section
    assert p.blocks[-1].heading_path == ("Next",)


def test_valid_tiny_dataset() -> None:
    assert validate_dataset(tiny()) == []


@pytest.mark.parametrize(
    ("override", "fragment"),
    [
        ({"relevant_blocks": {"p-one.nope": 2}}, "dangling relevant block"),
        ({"relevant_blocks": {"p-one.fox": 3}}, "grade"),
        ({"relevant_pages": ("p-two",)}, "relevant_pages"),
        ({"expected_citations": ("p-one.item",)}, "not a relevant block"),
        ({"expected_citations": ()}, "needs expected citations"),
        ({"answerable": False}, "unanswerable must have no relevant"),
        ({"text": "unrelated thing"}, "duplicate query text"),
        ({"id": "ev-002"}, "duplicate query id"),
    ],
)
def test_validator_detects(override: dict[str, Any], fragment: str) -> None:
    errors = validate_dataset(tiny(**override))
    assert any(fragment in e for e in errors), errors


def test_validator_detects_duplicate_blocks_and_pii() -> None:
    dup = EvalDataset(
        name="tiny",
        version="1.0.0",
        split="eval",
        description="t",
        pages=(page("p", "A", "x", "same {k}\nagain {k}\nmail jane.doe@example.com {mail}"),),
        queries=(),
    )
    errors = validate_dataset(dup)
    assert any("duplicate block key" in e for e in errors)
    assert any("email" in e for e in errors)


def test_coverage_requires_size_and_types() -> None:
    errors = check_eval_coverage(tiny())
    assert any("need >= 150 queries" in e for e in errors)
    assert any("no queries of type multi_page" in e for e in errors)


def test_committed_dataset_is_current_and_hash_matches() -> None:
    root = default_evaluation_root()
    manifest = load_manifest(dataset_dir(root))
    for split, built in (("eval", build_eval()), ("train", build_train())):
        assert manifest[split].content_sha256 == manifest_entry(built).content_sha256
        loaded = load_split(split, root)  # type: ignore[arg-type]
        assert canonical_json(loaded) == canonical_json(built)
        assert manifest[split].num_examples == len(loaded.queries)


def test_published_eval_split_meets_requirements() -> None:
    evaluation = load_split("eval")
    assert validate_dataset(evaluation) == []
    assert check_eval_coverage(evaluation) == []
    assert 35 <= len(evaluation.pages) <= 50
    assert 300 <= len(evaluation.blocks()) <= 500
    counts = Counter(q.type for q in evaluation.queries)
    assert len(evaluation.queries) >= 150 and counts["no_answer"] >= 15
    assert evaluation.synthetic and "SYNTHETIC" in evaluation.description
    assert any("injected" in b.key for b in evaluation.blocks())  # prompt-injection document


def test_train_split_is_valid_and_disjoint_from_eval() -> None:
    train, evaluation = load_split("train"), load_split("eval")
    assert validate_dataset(train) == []
    assert check_disjoint(train, evaluation) == []
    assert len(train.queries) >= 40


def test_tampered_dataset_fails_hash_check(tmp_path: Any) -> None:
    from devasya_ml.evaluation.dataset import load_dataset

    root = default_evaluation_root()
    manifest = load_manifest(dataset_dir(root))
    path = tmp_path / "eval.json"
    path.write_bytes((dataset_dir(root) / "eval.json").read_bytes() + b" ")
    with pytest.raises(ValueError, match="hash"):
        load_dataset(path, verify=manifest["eval"])
