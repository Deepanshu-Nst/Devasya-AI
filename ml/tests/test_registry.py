import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from devasya_ml.common.artifacts import ModelArtifact
from devasya_ml.registry import (
    ArtifactError,
    inspect_artifact,
    list_artifacts,
    main,
    primary_weights,
    require_valid,
)


def write_artifact(
    root: Path,
    task: str = "reranking",
    version: str = "1.0.0",
    *,
    weights: bytes = b"weights-bytes",
    sha: str | None = None,
    meta_task: str | None = None,
) -> Path:
    directory = root / task / version
    directory.mkdir(parents=True)
    (directory / "model.safetensors").write_bytes(weights)
    (directory / "tokenizer.json").write_text("{}")
    artifact = ModelArtifact(
        name="test-model",
        version=version,
        task=meta_task or task,
        base_model="example/base@abc",
        dataset_version="1.0.0-train",
        metrics={"ndcg@10": 0.5},
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        git_sha="abc1234",
        weights_sha256=sha or hashlib.sha256(weights).hexdigest(),
    )
    (directory / "artifact.json").write_text(artifact.model_dump_json())
    (directory / "train_config.json").write_text("{}")
    return directory


def test_valid_artifact_record(tmp_path: Path) -> None:
    directory = write_artifact(tmp_path)
    record = inspect_artifact(directory, expected_task="reranking")
    assert record.valid and record.problem is None
    assert record.model_key == "test-model@1.0.0"
    assert record.sha256 == record.actual_sha256
    assert record.weights_file == "model.safetensors"
    assert record.has_train_config
    assert record.metrics == {"ndcg@10": 0.5}
    assert require_valid(directory, task="reranking").valid


def test_checksum_mismatch_is_invalid(tmp_path: Path) -> None:
    directory = write_artifact(tmp_path, sha="0" * 64)
    record = inspect_artifact(directory)
    assert not record.valid
    assert record.problem == "weights checksum mismatch"
    with pytest.raises(ArtifactError, match="checksum"):
        require_valid(directory, task="reranking")


def test_tampered_weights_are_detected(tmp_path: Path) -> None:
    directory = write_artifact(tmp_path)
    (directory / "model.safetensors").write_bytes(b"tampered")
    assert inspect_artifact(directory).problem == "weights checksum mismatch"


def test_wrong_task_missing_dir_and_bad_metadata(tmp_path: Path) -> None:
    directory = write_artifact(tmp_path, task="embeddings")
    assert "expected 'reranking'" in (
        inspect_artifact(directory, expected_task="reranking").problem or ""
    )
    assert inspect_artifact(tmp_path / "nope").problem == "artifact directory not found"
    (directory / "artifact.json").write_text(json.dumps({"name": "x"}))
    record = inspect_artifact(directory)
    assert not record.valid and "invalid" in (record.problem or "")
    (directory / "artifact.json").unlink()
    assert inspect_artifact(directory).problem == "artifact.json not found"


def test_version_directory_mismatch(tmp_path: Path) -> None:
    directory = write_artifact(tmp_path, version="1.0.0")
    renamed = directory.rename(directory.parent / "2.0.0")
    assert "does not match version" in (inspect_artifact(renamed).problem or "")


def test_no_weights(tmp_path: Path) -> None:
    directory = write_artifact(tmp_path)
    (directory / "model.safetensors").unlink()
    assert inspect_artifact(directory).problem == "no weights file (*.safetensors or *.pt)"


def test_primary_weights_prefers_largest_safetensors_then_pt(tmp_path: Path) -> None:
    (tmp_path / "head.safetensors").write_bytes(b"1")
    (tmp_path / "model.safetensors").write_bytes(b"1234")
    (tmp_path / "big.pt").write_bytes(b"123456789")
    assert primary_weights(tmp_path) == tmp_path / "model.safetensors"
    for p in tmp_path.glob("*.safetensors"):
        p.unlink()
    assert primary_weights(tmp_path) == tmp_path / "big.pt"


def test_list_artifacts_sorted_and_filtered(tmp_path: Path) -> None:
    write_artifact(tmp_path, "reranking", "0.2.0")
    write_artifact(tmp_path, "reranking", "0.1.0")
    write_artifact(tmp_path, "embeddings", "0.1.0", sha="1" * 64)
    write_artifact(tmp_path, "classification", "0.1.0", meta_task="reranking")
    (tmp_path / "_checkpoints" / "x").mkdir(parents=True)
    records = list_artifacts(tmp_path)
    assert [(r.task, r.version) for r in records] == [
        ("reranking", "0.1.0"),  # metadata task; directory says classification
        ("embeddings", "0.1.0"),
        ("reranking", "0.1.0"),
        ("reranking", "0.2.0"),
    ]
    assert [r.valid for r in records] == [False, False, True, True]
    assert len(list_artifacts(tmp_path, task="reranking")) == 2
    assert list_artifacts(tmp_path / "missing") == []
    unchecked = list_artifacts(tmp_path, task="embeddings", verify_checksum=False)
    assert unchecked[0].valid and unchecked[0].actual_sha256 is None


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = write_artifact(tmp_path)
    assert main(["list", "--root", str(tmp_path), "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed[0]["valid"] is True and listed[0]["name"] == "test-model"
    assert main(["verify", str(good), "--task", "reranking"]) == 0
    capsys.readouterr()
    assert main(["verify", str(good), "--task", "embeddings"]) == 1
    assert main(["list", "--root", str(tmp_path / "none")]) == 0
    assert "no artifacts" in capsys.readouterr().out
