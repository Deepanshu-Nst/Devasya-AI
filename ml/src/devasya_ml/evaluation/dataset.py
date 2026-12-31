"""Evaluation dataset schema, loading and manifest handling.

The datasets are synthetic: a fictional company workspace written for this repository.
They contain no personal data and no real company information.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from devasya_ml.common.artifacts import SemVer, Slug
from devasya_ml.common.datasets import DatasetVersion

DATASET_NAME = "workspace-eval"
DATASET_VERSION = "1.0.0"
DATASET_CREATED_AT = datetime(2026, 7, 1, tzinfo=UTC)

QueryType = Literal[
    "keyword",
    "paraphrase",
    "multi_page",
    "entity",
    "historical",
    "contradiction",
    "nested",
    "similar_incorrect",
    "no_answer",
    "injection_probe",
]
QUERY_TYPES: tuple[str, ...] = (
    "keyword",
    "paraphrase",
    "multi_page",
    "entity",
    "historical",
    "contradiction",
    "nested",
    "similar_incorrect",
    "no_answer",
    "injection_probe",
)
BlockType = Literal[
    "paragraph", "heading", "bulletListItem", "numberedListItem", "table", "quote", "codeBlock"
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class EvalBlock(_Frozen):
    """One projected block. ``key`` is ``<page_key>.<tag>`` and becomes ``source_block_id``."""

    key: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*\.[a-z0-9][a-z0-9_-]*$", max_length=120)
    block_type: BlockType
    text: str = Field(min_length=1, max_length=20000)
    heading_path: tuple[str, ...] = ()
    depth: int = Field(default=0, ge=0, le=8)
    parent_key: str | None = None

    @property
    def page_key(self) -> str:
        return self.key.split(".", 1)[0]


class EvalPage(_Frozen):
    key: Slug
    title: str = Field(min_length=1, max_length=200)
    area: str = Field(min_length=1, description="Department / topic area, for reading only.")
    blocks: tuple[EvalBlock, ...] = Field(min_length=1)


class EvalQuery(_Frozen):
    id: str = Field(pattern=r"^[a-z]{1,3}-\d{3}$")
    type: QueryType
    text: str = Field(min_length=3, max_length=500)
    relevant_blocks: Mapping[str, int] = Field(default_factory=dict)
    relevant_pages: tuple[str, ...] = ()
    expected_citations: tuple[str, ...] = ()
    answerable: bool
    notes: str = ""


class EvalDataset(_Frozen):
    name: Slug
    version: SemVer
    split: Literal["train", "eval"]
    synthetic: Literal[True] = True
    description: str
    pages: tuple[EvalPage, ...]
    queries: tuple[EvalQuery, ...]

    def blocks(self) -> list[EvalBlock]:
        return [block for page in self.pages for block in page.blocks]

    def block_index(self) -> dict[str, EvalBlock]:
        return {block.key: block for block in self.blocks()}

    def block_to_page(self) -> dict[str, str]:
        return {block.key: block.page_key for block in self.blocks()}

    def page_titles(self) -> dict[str, str]:
        return {page.key: page.title for page in self.pages}


def dataset_dir(root: Path, name: str = DATASET_NAME, version: str = DATASET_VERSION) -> Path:
    return root / "datasets" / name / f"v{version}"


def default_evaluation_root() -> Path:
    """``ml/evaluation`` of this checkout."""
    return Path(__file__).resolve().parents[3] / "evaluation"


def canonical_json(dataset: EvalDataset) -> bytes:
    """Deterministic serialisation: sorted keys, 1-space indent, trailing newline."""
    payload = dataset.model_dump(mode="json")
    return (json.dumps(payload, sort_keys=True, indent=1, ensure_ascii=False) + "\n").encode()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_entry(dataset: EvalDataset) -> DatasetVersion:
    return DatasetVersion(
        name=dataset.name,
        version=dataset.version,
        split=dataset.split,
        num_examples=len(dataset.queries),
        content_sha256=sha256_hex(canonical_json(dataset)),
        created_at=DATASET_CREATED_AT,
        description=dataset.description,
    )


def load_dataset(path: Path, *, verify: DatasetVersion | None = None) -> EvalDataset:
    raw = path.read_bytes()
    if verify is not None and sha256_hex(raw) != verify.content_sha256:
        raise ValueError(f"{path.name}: content hash does not match the manifest")
    return EvalDataset.model_validate_json(raw)


def load_manifest(directory: Path) -> dict[str, DatasetVersion]:
    """Manifest entries keyed by split."""
    entries = json.loads((directory / "manifest.json").read_text())
    return {item["split"]: DatasetVersion.model_validate(item) for item in entries["datasets"]}


def load_split(split: Literal["train", "eval"], root: Path | None = None) -> EvalDataset:
    """Load a split and verify it against the manifest hash."""
    directory = dataset_dir(root or default_evaluation_root())
    manifest = load_manifest(directory)
    return load_dataset(directory / f"{split}.json", verify=manifest[split])
