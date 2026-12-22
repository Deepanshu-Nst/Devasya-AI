"""Dataset version metadata. Evaluation datasets are frozen and versioned.

Datasets must not contain PII. Synthetic datasets are allowed when labelled as such; silent
fallbacks to dummy stand-in data are forbidden.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from devasya_ml.common.artifacts import SemVer, Sha256Hex, Slug


class DatasetVersion(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Slug
    version: SemVer
    split: Literal["train", "validation", "test", "eval"]
    num_examples: int = Field(ge=1)
    content_sha256: Sha256Hex
    created_at: datetime
    contains_pii: Literal[False] = Field(
        default=False, description="Datasets with PII are not allowed."
    )
    description: str = ""
