import hashlib
import json
import random
from datetime import UTC, datetime
from pathlib import Path

import pytest

from devasya_ml.classification import dataset as ds
from devasya_ml.classification.metrics import (
    accuracy,
    confusion,
    expected_calibration_error,
    macro_f1,
    per_class,
    summarize,
)
from devasya_ml.classification.templates import LABELS, TEMPLATES
from devasya_ml.common.artifacts import ModelArtifact

# ------------------------------------------------------------------ metrics


def test_accuracy_per_class_and_macro_f1() -> None:
    truth = ["a", "a", "b", "b", "c"]
    pred = ["a", "b", "b", "b", "a"]
    assert accuracy(truth, pred) == pytest.approx(0.6)
    rows = per_class(truth, pred, ["a", "b", "c"])
    assert rows["a"] == {"precision": 0.5, "recall": 0.5, "f1": 0.5, "support": 2.0}
    assert rows["b"]["precision"] == pytest.approx(2 / 3)
    assert rows["b"]["recall"] == 1.0
    assert rows["c"] == {"precision": 0.0, "recall": 0.0, "f1": 0.0, "support": 1.0}
    assert macro_f1(truth, pred, ["a", "b", "c"]) == pytest.approx((0.5 + 0.8 + 0.0) / 3)
    # labels absent from the truth do not count (OOD sets are incomplete)
    assert macro_f1(["a"], ["a"], ["a", "b"]) == 1.0


def test_confusion_matrix() -> None:
    matrix = confusion(["a", "b", "b"], ["a", "a", "b"], ["a", "b"])
    assert matrix == {"a": {"a": 1, "b": 0}, "b": {"a": 1, "b": 1}}


def test_expected_calibration_error() -> None:
    assert expected_calibration_error([1.0, 1.0], [True, True]) == 0.0
    assert expected_calibration_error([1.0, 1.0], [False, False]) == 1.0
    # one bin at 0.75 confidence with 50% accuracy -> 0.25
    assert expected_calibration_error([0.75, 0.75], [True, False]) == pytest.approx(0.25)
    with pytest.raises(ValueError, match="non-empty"):
        expected_calibration_error([], [])


def test_metric_inputs_are_checked() -> None:
    with pytest.raises(ValueError, match="equally long"):
        accuracy(["a"], ["a", "b"])
    summary = summarize(["a", "b"], ["a", "a"], [0.9, 0.6], ["a", "b"])
    assert summary["accuracy"] == 0.5 and summary["examples"] == 2


# ------------------------------------------------------------------ dataset


def test_every_label_has_templates_in_every_split() -> None:
    assert set(TEMPLATES) == set(LABELS)
    for label in LABELS:
        splits = [ds.template_split(i) for i in range(len(TEMPLATES[label]))]
        assert {"train", "validation", "test"} <= set(splits)


def test_render_fills_every_slot_and_reports_people() -> None:
    for label in LABELS:
        for template in TEMPLATES[label]:
            text, people = ds.render(template, random.Random(1), "arabic")
            assert "{" not in text and "[[" not in text, (label, template[:30])
            for name in people:
                assert name.split()[0] in text


def test_generation_is_deterministic_and_template_disjoint() -> None:
    first, again = ds.generate_synthetic(), ds.generate_synthetic()
    assert first == again
    assert ds.validate({**first, "ood": []}) == []
    train_templates = {e.template_id for e in first["train"]}
    assert not train_templates & {e.template_id for e in first["test"]}
    assert not train_templates & {e.template_id for e in first["validation"]}
    groups = {e.name_group for e in first["test"] if e.people}
    assert len(groups) == 6


def test_stored_dataset_matches_manifest_and_generator() -> None:
    directory = ds.default_dir()
    assert ds.check(directory) == []
    meta = json.loads((directory / "manifest.json").read_text())
    assert meta["synthetic"] is True and meta["contains_pii"] is False
    test = ds.load("test")
    assert len(test) == meta["splits"]["test"]["examples"]
    ood = ds.load("ood")
    assert all(e.source.startswith("workspace-eval:") and e.rule for e in ood)


def test_load_rejects_a_modified_file(tmp_path: Path) -> None:
    for name in ("manifest.json", "train.jsonl"):
        (tmp_path / name).write_bytes((ds.default_dir() / name).read_bytes())
    with (tmp_path / "train.jsonl").open("a") as handle:
        handle.write("\n")
    with pytest.raises(ValueError, match="sha256"):
        ds.load("train", tmp_path)


# ------------------------------------------------------------------ tiny real model


def _tiny_artifact(root: Path) -> Path:
    """A real (randomly initialised, 2-layer, 32-d) BERT classifier artifact. Uses the cached
    MiniLM tokenizer; skips when it is not in the local Hugging Face cache."""
    transformers = pytest.importorskip("transformers")
    from safetensors.torch import save_file

    from devasya_ml.classification.model import build_module

    try:
        tokenizer = transformers.AutoTokenizer.from_pretrained(
            "sentence-transformers/all-MiniLM-L6-v2",
            revision="1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
            local_files_only=True,
        )
    except OSError:
        pytest.skip("MiniLM tokenizer not in the local cache")
    import torch

    torch.manual_seed(0)
    config = transformers.BertConfig(
        vocab_size=tokenizer.vocab_size,
        hidden_size=32,
        num_hidden_layers=2,
        num_attention_heads=2,
        intermediate_size=64,
    )
    module = build_module(transformers.BertModel(config), len(LABELS), 0.0)
    target = root / "classification" / "0.0.1"
    target.mkdir(parents=True)
    save_file(
        {k: v.contiguous() for k, v in module.state_dict().items()},
        str(target / "model.safetensors"),
    )
    config.save_pretrained(str(target))
    tokenizer.save_pretrained(str(target))
    (target / "labels.json").write_text(
        json.dumps({"labels": list(LABELS), "max_length": 64, "pooling": "mean"})
    )
    artifact = ModelArtifact(
        name="tiny-test-classifier",
        version="0.0.1",
        task="classification",
        base_model="random-init-bert-tiny",
        dataset_version="none",
        metrics={},
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        git_sha="abc1234",
        weights_sha256=hashlib.sha256((target / "model.safetensors").read_bytes()).hexdigest(),
    )
    (target / "artifact.json").write_text(artifact.model_dump_json())
    return target


def test_content_type_classifier_predicts_distributions(tmp_path: Path) -> None:
    from devasya_ml.classification.model import ContentTypeClassifier

    target = _tiny_artifact(tmp_path)
    classifier = ContentTypeClassifier(target, device="cpu", batch_size=2)
    texts = ["Decision: we use Postgres.", "TODO\n- fix the build", "Who owns pricing?"]
    preds = classifier.predict(texts)
    assert classifier.model_key == "tiny-test-classifier@0.0.1"
    assert len(preds) == 3
    for p in preds:
        assert p.label in LABELS
        assert set(p.scores) == set(LABELS)
        assert sum(p.scores.values()) == pytest.approx(1.0, abs=1e-5)
        assert p.confidence == pytest.approx(max(p.scores.values()))
    assert classifier.predict(texts) == preds  # deterministic in eval mode
    assert classifier.predict([]) == []


def test_content_type_classifier_refuses_tampered_weights(tmp_path: Path) -> None:
    from devasya_ml.classification.model import ContentTypeClassifier
    from devasya_ml.registry import ArtifactError

    target = _tiny_artifact(tmp_path)
    with (target / "model.safetensors").open("ab") as handle:
        handle.write(b"x")
    with pytest.raises(ArtifactError, match="checksum"):
        ContentTypeClassifier(target).load()
