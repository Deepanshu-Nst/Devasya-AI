"""Fine-tuned artifact adapters: registry verification, fallback and model keys (M6)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from devasya_ml.common.artifacts import ModelArtifact

from devasya_api.core.config import Settings
from devasya_api.knowledge.classifier import (
    CONTENT_TYPES,
    LocalContentClassifier,
    build_classifier,
)
from devasya_api.knowledge.errors import ProviderUnavailableError
from devasya_api.knowledge.providers import build_embedder, build_reranker, verified_artifact

ML_ARTIFACTS = Path(__file__).resolve().parents[4] / "ml" / "artifacts"


def _write_artifact(
    root: Path, task: str, version: str = "1.2.3", *, sha: str | None = None
) -> Path:
    directory = root / task / version
    directory.mkdir(parents=True)
    weights = b"not-real-weights"
    (directory / "model.safetensors").write_bytes(weights)
    artifact = ModelArtifact(
        name=f"test-{task}",
        version=version,
        task=task,
        base_model="example/base@abc",
        dataset_version="1.0.0-train",
        metrics={},
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        git_sha="abc1234",
        weights_sha256=sha or hashlib.sha256(weights).hexdigest(),
    )
    (directory / "artifact.json").write_text(artifact.model_dump_json())
    return directory


def _settings(**overrides: Any) -> Settings:
    return Settings(
        app_env="test", embedding_provider="local", reranker_provider="local", **overrides
    )


# ------------------------------------------------------------------ reranker / embedder


def test_reranker_without_artifact_uses_the_base_model() -> None:
    reranker = build_reranker(_settings())
    assert reranker is not None
    assert reranker.model_key == "cross-encoder/ms-marco-MiniLM-L-6-v2@233902d25c44"


def test_valid_reranker_artifact_is_named_by_name_and_version(tmp_path: Path) -> None:
    sys.modules.pop("torch", None)
    directory = _write_artifact(tmp_path, "reranking")
    reranker = build_reranker(_settings(reranker_artifact_dir=directory))
    assert reranker is not None
    assert reranker.model_key == "test-reranking@1.2.3"
    assert "torch" not in sys.modules  # verification is hashlib only; weights load lazily


def test_invalid_reranker_artifact_falls_back_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    bad = _write_artifact(tmp_path, "reranking", sha="0" * 64)
    with caplog.at_level(logging.WARNING, logger="devasya_api.knowledge.providers"):
        reranker = build_reranker(_settings(reranker_artifact_dir=bad))
    assert reranker is not None
    assert reranker.model_key.startswith("cross-encoder/ms-marco-MiniLM-L-6-v2@")
    record = next(r for r in caplog.records if "rejected" in r.getMessage())
    assert record.__dict__["problem"] == "weights checksum mismatch"
    assert str(tmp_path) not in record.getMessage()
    missing = build_reranker(_settings(reranker_artifact_dir=tmp_path / "nope"))
    assert missing is not None
    assert missing.model_key.startswith("cross-encoder/")


def test_artifact_of_the_wrong_task_is_rejected(tmp_path: Path) -> None:
    directory = _write_artifact(tmp_path, "embeddings")
    assert verified_artifact(directory, "reranking") is None
    reranker = build_reranker(_settings(reranker_artifact_dir=directory))
    assert reranker is not None
    assert reranker.model_key.startswith("cross-encoder/")


def test_embedding_artifact_key_and_dimensions(tmp_path: Path) -> None:
    directory = _write_artifact(tmp_path, "embeddings", "0.1.0")
    embedder = build_embedder(_settings(embedding_artifact_dir=directory))
    assert embedder is not None
    assert embedder.model_key == "test-embeddings@0.1.0"
    assert embedder.info.model_name == "test-embeddings"
    assert embedder.info.model_revision == "0.1.0"
    assert embedder.info.dimensions == 384


def test_invalid_embedding_artifact_falls_back_to_the_base_key(tmp_path: Path) -> None:
    bad = _write_artifact(tmp_path, "embeddings", sha="1" * 64)
    settings = _settings(embedding_artifact_dir=bad)
    embedder = build_embedder(settings)
    assert embedder is not None
    assert embedder.model_key == settings.embedding_model_key


@pytest.mark.skipif(
    not (ML_ARTIFACTS / "embeddings" / "0.1.0" / "artifact.json").is_file(),
    reason="fine-tuned embedding artifact not trained in this checkout",
)
async def test_real_fine_tuned_embedder_produces_384_dimensional_vectors() -> None:
    pytest.importorskip("sentence_transformers")
    embedder = build_embedder(
        _settings(
            embedding_artifact_dir=ML_ARTIFACTS / "embeddings" / "0.1.0", embedding_device="cpu"
        )
    )
    assert embedder is not None
    assert embedder.model_key == "bge-small-lumora@0.1.0"
    vectors = await embedder.embed_documents(["Spare parts ship from Rotterdam."])
    query = await embedder.embed_query("where do spare parts ship from")
    assert len(vectors[0]) == len(query) == 384


@pytest.mark.skipif(
    not (ML_ARTIFACTS / "reranking" / "0.1.0" / "artifact.json").is_file(),
    reason="fine-tuned reranker artifact not trained in this checkout",
)
async def test_real_fine_tuned_reranker_scores_pairs() -> None:
    pytest.importorskip("sentence_transformers")
    reranker = build_reranker(
        _settings(reranker_artifact_dir=ML_ARTIFACTS / "reranking" / "0.1.0", reranker_device="cpu")
    )
    assert reranker is not None
    assert reranker.model_key == "reranker-minilm-l6-lumora@0.1.0"
    scores = await reranker.score(
        "how long is the battery warranty",
        ["The battery pack is covered for 12 months.", "Badge access starts at 07:00."],
    )
    assert scores[0] > scores[1]


# ------------------------------------------------------------------ classifier


def test_classifier_is_none_when_unset_or_invalid(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert build_classifier(Settings(app_env="test")) is None
    bad = _write_artifact(tmp_path, "classification", sha="2" * 64)
    with caplog.at_level(logging.WARNING):
        assert build_classifier(Settings(app_env="test", classifier_artifact_dir=bad)) is None
    assert any("rejected" in r.getMessage() for r in caplog.records)


def test_classifier_with_unexpected_labels_is_rejected(tmp_path: Path) -> None:
    directory = _write_artifact(tmp_path, "classification")
    (directory / "labels.json").write_text(json.dumps({"labels": ["a", "b"], "max_length": 32}))
    assert build_classifier(Settings(app_env="test", classifier_artifact_dir=directory)) is None
    (directory / "labels.json").unlink()
    assert build_classifier(Settings(app_env="test", classifier_artifact_dir=directory)) is None


def _tiny_classifier_artifact(root: Path) -> Path:
    """A real randomly initialised 2-layer BERT classifier (test only; outputs carry no
    meaning). Needs torch/transformers and the cached MiniLM tokenizer."""
    transformers = pytest.importorskip("transformers")
    from devasya_ml.classification.model import build_module
    from safetensors.torch import save_file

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
    module = build_module(transformers.BertModel(config), len(CONTENT_TYPES), 0.0)
    directory = root / "classification" / "0.0.1"
    directory.mkdir(parents=True)
    save_file(
        {k: v.contiguous() for k, v in module.state_dict().items()},
        str(directory / "model.safetensors"),
    )
    config.save_pretrained(str(directory))
    tokenizer.save_pretrained(str(directory))
    (directory / "labels.json").write_text(
        json.dumps({"labels": list(CONTENT_TYPES), "max_length": 64})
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
        weights_sha256=hashlib.sha256((directory / "model.safetensors").read_bytes()).hexdigest(),
    )
    (directory / "artifact.json").write_text(artifact.model_dump_json())
    return directory


async def test_classifier_runs_the_model_off_the_event_loop(tmp_path: Path) -> None:
    directory = _tiny_classifier_artifact(tmp_path)
    classifier = build_classifier(
        Settings(app_env="test", classifier_artifact_dir=directory, classifier_device="cpu")
    )
    assert isinstance(classifier, LocalContentClassifier)
    assert classifier.version == "tiny-test-classifier@0.0.1"
    threads: set[int] = set()
    inner_predict = classifier._inner.predict

    def recording(texts):  # type: ignore[no-untyped-def]
        threads.add(threading.get_ident())
        return inner_predict(texts)

    classifier._inner.predict = recording  # type: ignore[method-assign]
    preds = await classifier.classify(["Decision: we use Postgres.", "Who owns pricing?"])
    assert threads
    assert threading.get_ident() not in threads
    assert len(preds) == 2
    for p in preds:
        assert p.label in CONTENT_TYPES
        assert sum(p.scores.values()) == pytest.approx(1.0, abs=1e-5)
    assert await classifier.classify([]) == []
    with pytest.raises(ValueError, match="at most"):
        await classifier.classify(["x"] * 65)
    results = await asyncio.gather(*(classifier.classify(["same text"]) for _ in range(3)))
    assert results[0] == results[1] == results[2]


async def test_classifier_rejects_invalid_model_output(tmp_path: Path) -> None:
    from devasya_ml.classification.model import Prediction as MlPrediction

    directory = _tiny_classifier_artifact(tmp_path)
    classifier = build_classifier(Settings(app_env="test", classifier_artifact_dir=directory))
    assert classifier is not None
    classifier._inner.predict = lambda texts: [MlPrediction("unknown", 0.9, {})]  # type: ignore[method-assign]
    with pytest.raises(ProviderUnavailableError):
        await classifier.classify(["x"])
