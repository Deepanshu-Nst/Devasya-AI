from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from devasya_ml.common.artifacts import ModelArtifact
from devasya_ml.common.datasets import DatasetVersion


def make(**overrides: Any) -> ModelArtifact:
    data: dict[str, Any] = {
        "name": "bi-encoder",
        "version": "1.2.3",
        "task": "embeddings",
        "base_model": "example/base",
        "dataset_version": "1.0.0",
        "metrics": {"recall@10": 0.5},
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "git_sha": "abc1234",
        "weights_sha256": "a" * 64,
    }
    data.update(overrides)
    return ModelArtifact(**data)


def test_valid_artifact_and_registry_path() -> None:
    assert str(make().registry_path()) == "artifacts/embeddings/1.2.3"


@pytest.mark.parametrize("version", ["1.0", "v1.0.0", "01.0.0", "1.0.0.0", ""])
def test_rejects_bad_semver(version: str) -> None:
    with pytest.raises(ValidationError):
        make(version=version)


@pytest.mark.parametrize("version", ["1.0.0-rc.1", "0.1.0+build.5"])
def test_accepts_prerelease_semver(version: str) -> None:
    assert make(version=version).version == version


@pytest.mark.parametrize("sha", ["", "a" * 63, "A" * 64, "g" * 64])
def test_rejects_bad_sha256(sha: str) -> None:
    with pytest.raises(ValidationError):
        make(weights_sha256=sha)


def test_rejects_extra_fields_and_bad_task() -> None:
    with pytest.raises(ValidationError):
        make(unknown=1)
    with pytest.raises(ValidationError):
        make(task="../etc")


def test_dataset_version_rejects_pii_flag() -> None:
    kwargs: dict[str, Any] = {
        "name": "eval-set",
        "version": "1.0.0",
        "split": "eval",
        "num_examples": 1,
        "content_sha256": "b" * 64,
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
    }
    assert DatasetVersion(**kwargs).contains_pii is False
    with pytest.raises(ValidationError):
        DatasetVersion(**kwargs, contains_pii=True)
