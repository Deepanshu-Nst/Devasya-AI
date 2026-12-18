"""Model artifact metadata.

Registry layout (git-ignored): ``ml/artifacts/<task>/<version>/``
containing the weights and an ``artifact.json`` serialized from ``ModelArtifact``.

Fallbacks to zero vectors or dummy models are FORBIDDEN. If an artifact is missing or
fails validation, consumers must raise, never substitute placeholder output.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import PurePosixPath
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

SEMVER_PATTERN = (
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
SHA256_PATTERN = r"^[0-9a-f]{64}$"
GIT_SHA_PATTERN = r"^[0-9a-f]{7,40}$"

SemVer = Annotated[str, StringConstraints(pattern=SEMVER_PATTERN)]
Sha256Hex = Annotated[str, StringConstraints(pattern=SHA256_PATTERN)]
GitSha = Annotated[str, StringConstraints(pattern=GIT_SHA_PATTERN)]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]*$")]


class ModelArtifact(BaseModel):
    """Metadata describing one versioned, immutable model artifact."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Slug
    version: SemVer
    task: Slug = Field(description="e.g. embeddings, auto_filing, reranking, speech")
    base_model: str = Field(min_length=1)
    dataset_version: str = Field(min_length=1)
    metrics: dict[str, float]
    created_at: datetime
    git_sha: GitSha
    weights_sha256: Sha256Hex

    def registry_path(self) -> PurePosixPath:
        """Relative registry location: ``artifacts/<task>/<version>``."""
        return PurePosixPath("artifacts") / self.task / self.version
