"""Model registry: list and verify versioned artifacts under ``ml/artifacts``.

Layout (git-ignored)::

    <root>/<task>/<version>/artifact.json   # ModelArtifact
    <root>/<task>/<version>/train_config.json
    <root>/<task>/<version>/<weights>       # checksummed, see primary_weights()

``artifact.json.weights_sha256`` is the sha256 of the *primary weights file*: the largest
top-level ``*.safetensors`` file, or, when there is none, the largest ``*.pt`` file. A record
is ``valid`` only when the metadata parses, the task and version agree with the directory,
and the checksum matches. Consumers (the API adapters) refuse invalid artifacts.

Pure Python (pydantic + hashlib): importing this module never loads torch.

    uv run python -m devasya_ml.registry list [--root DIR] [--task TASK] [--json]
    uv run python -m devasya_ml.registry verify <artifact-dir> [--task TASK]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from devasya_ml.common.artifacts import ModelArtifact

ARTIFACT_FILE = "artifact.json"
TRAIN_CONFIG_FILE = "train_config.json"
TASKS = ("reranking", "embeddings", "classification", "link_prediction")
_CHUNK = 1 << 20


class ArtifactError(RuntimeError):
    """Raised by :func:`require_valid` for a missing or invalid artifact."""


class ArtifactRecord(BaseModel):
    """What the registry knows about one artifact directory (never weights content)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str
    task: str | None = None
    name: str | None = None
    version: str | None = None
    base_model: str | None = None
    dataset_version: str | None = None
    metrics: dict[str, float] = {}
    sha256: str | None = None  # expected, from artifact.json
    actual_sha256: str | None = None  # computed from the weights file (None if not checked)
    weights_file: str | None = None
    weights_bytes: int | None = None
    created_at: datetime | None = None
    git_sha: str | None = None
    has_train_config: bool = False
    valid: bool = False
    problem: str | None = None

    @property
    def model_key(self) -> str | None:
        """``<name>@<version>``: the identifier adapters report for a fine-tuned model."""
        if self.name is None or self.version is None:
            return None
        return f"{self.name}@{self.version}"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def primary_weights(directory: Path) -> Path | None:
    """The checksummed weights file of an artifact directory (top level only)."""
    for pattern in ("*.safetensors", "*.pt"):
        files = sorted(p for p in directory.glob(pattern) if p.is_file())
        if files:
            return max(files, key=lambda p: (p.stat().st_size, p.name))
    return None


def load_metadata(directory: Path) -> ModelArtifact:
    """Parse ``artifact.json`` (raises ``ArtifactError``)."""
    meta = directory / ARTIFACT_FILE
    if not meta.is_file():
        raise ArtifactError(f"{ARTIFACT_FILE} not found")
    try:
        return ModelArtifact.model_validate_json(meta.read_bytes())
    except (ValidationError, ValueError) as exc:
        raise ArtifactError(f"{ARTIFACT_FILE} is invalid ({type(exc).__name__})") from exc


def inspect_artifact(
    directory: Path,
    *,
    expected_task: str | None = None,
    verify_checksum: bool = True,
) -> ArtifactRecord:
    """Describe and verify one artifact directory. Never raises for a bad artifact."""
    directory = Path(directory)
    base: dict[str, object] = {"path": str(directory)}
    if not directory.is_dir():
        return ArtifactRecord.model_validate({**base, "problem": "artifact directory not found"})
    base["has_train_config"] = (directory / TRAIN_CONFIG_FILE).is_file()
    try:
        artifact = load_metadata(directory)
    except ArtifactError as exc:
        return ArtifactRecord.model_validate({**base, "problem": str(exc)})
    fields: dict[str, object] = {
        **base,
        "task": artifact.task,
        "name": artifact.name,
        "version": artifact.version,
        "base_model": artifact.base_model,
        "dataset_version": artifact.dataset_version,
        "metrics": dict(artifact.metrics),
        "sha256": artifact.weights_sha256,
        "created_at": artifact.created_at,
        "git_sha": artifact.git_sha,
    }
    weights = primary_weights(directory)
    if weights is not None:
        fields["weights_file"] = weights.name
        fields["weights_bytes"] = weights.stat().st_size

    problem: str | None = None
    if expected_task is not None and artifact.task != expected_task:
        problem = f"task is {artifact.task!r}, expected {expected_task!r}"
    elif directory.name != artifact.version:
        problem = f"directory name {directory.name!r} does not match version {artifact.version!r}"
    elif weights is None:
        problem = "no weights file (*.safetensors or *.pt)"
    elif verify_checksum:
        actual = sha256_file(weights)
        fields["actual_sha256"] = actual
        if actual != artifact.weights_sha256:
            problem = "weights checksum mismatch"
    fields["problem"] = problem
    fields["valid"] = problem is None
    return ArtifactRecord.model_validate(fields)


def require_valid(directory: Path, *, task: str) -> ArtifactRecord:
    """Verified record of ``directory`` for ``task``; raises ``ArtifactError`` otherwise."""
    record = inspect_artifact(directory, expected_task=task)
    if not record.valid:
        raise ArtifactError(record.problem or "invalid artifact")
    return record


def list_artifacts(
    root: Path, *, task: str | None = None, verify_checksum: bool = True
) -> list[ArtifactRecord]:
    """All ``<root>/<task>/<version>/`` artifact directories, sorted by task and version."""
    root = Path(root)
    if not root.is_dir():
        return []
    records: list[ArtifactRecord] = []
    for task_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        if task_dir.name.startswith((".", "_")) or (task and task_dir.name != task):
            continue
        for version_dir in sorted(p for p in task_dir.iterdir() if p.is_dir()):
            if version_dir.name.startswith((".", "_")):
                continue
            records.append(
                inspect_artifact(
                    version_dir, expected_task=task_dir.name, verify_checksum=verify_checksum
                )
            )
    return records


def default_root() -> Path:
    """``ml/artifacts`` of this checkout."""
    return Path(__file__).resolve().parents[2] / "artifacts"


def _print_table(records: list[ArtifactRecord]) -> None:
    header = ("task", "name", "version", "valid", "dataset", "created", "problem")
    rows = [
        (
            r.task or "?",
            r.name or "?",
            r.version or "?",
            "yes" if r.valid else "NO",
            r.dataset_version or "-",
            f"{r.created_at:%Y-%m-%d}" if r.created_at else "-",
            r.problem or "",
        )
        for r in records
    ]
    widths = [max(len(str(x)) for x in col) for col in zip(header, *rows, strict=False)]
    for row in (header, *rows):
        print("  ".join(str(v).ljust(w) for v, w in zip(row, widths, strict=True)).rstrip())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m devasya_ml.registry")
    sub = parser.add_subparsers(dest="command", required=True)
    p_list = sub.add_parser("list", help="list artifacts and verify checksums")
    p_list.add_argument("--root", type=Path, default=default_root())
    p_list.add_argument("--task", choices=TASKS, default=None)
    p_list.add_argument("--json", action="store_true")
    p_list.add_argument("--no-verify", action="store_true", help="skip weight checksums")
    p_verify = sub.add_parser("verify", help="verify one artifact directory")
    p_verify.add_argument("directory", type=Path)
    p_verify.add_argument("--task", choices=TASKS, default=None)
    args = parser.parse_args(argv)
    if args.command == "list":
        records = list_artifacts(args.root, task=args.task, verify_checksum=not args.no_verify)
        if args.json:
            print(json.dumps([r.model_dump(mode="json") for r in records], indent=1))
        elif records:
            _print_table(records)
        else:
            print(f"no artifacts under {args.root}")
        return 0
    record = inspect_artifact(args.directory, expected_task=args.task)
    print(json.dumps(record.model_dump(mode="json"), indent=1))
    return 0 if record.valid else 1


if __name__ == "__main__":
    sys.exit(main())
