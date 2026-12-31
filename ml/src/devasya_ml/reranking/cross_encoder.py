"""Local Cross-Encoder scoring of (query, passage) pairs with sentence-transformers.

Only a bounded candidate list is scored (the caller selects the top-N fused candidates).
Synchronous; run in a worker thread from async code.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from devasya_ml._device import DeviceChoice, resolve_device

if TYPE_CHECKING:  # pragma: no cover
    from sentence_transformers import CrossEncoder


class RerankerModelSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    max_length: int = Field(default=512, ge=16, le=8192)

    @property
    def model_key(self) -> str:
        return f"{self.name}@{self.revision[:12]}"


# cross-encoder/ms-marco-MiniLM-L-6-v2: 22.7M parameters, trained on MS MARCO passage
# ranking; outputs an unbounded relevance logit (higher is more relevant).
DEFAULT_RERANKER_MODEL = RerankerModelSpec(
    name="cross-encoder/ms-marco-MiniLM-L-6-v2",
    revision="233902d25c440f23af6f7d6e94d2946bac0bee0a",
    max_length=512,
)

MAX_PAIRS = 200


class Reranker(Protocol):
    @property
    def model_key(self) -> str: ...

    def score(self, query: str, passages: Sequence[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(
        self,
        spec: RerankerModelSpec,
        *,
        device: DeviceChoice = "auto",
        batch_size: int = 16,
        local_files_only: bool = False,
        local_dir: Path | None = None,
        model_key: str | None = None,
    ) -> None:
        """``local_dir`` loads a fine-tuned artifact directory instead of the hub revision;
        ``model_key`` then names it (``<name>@<version>``)."""
        self.spec = spec
        self._local_dir = local_dir
        self._model_key = model_key
        self._device_choice = device
        self._batch_size = batch_size
        self._local_files_only = local_files_only
        self._model: CrossEncoder | None = None
        self._lock = threading.Lock()
        self.device: str | None = None

    @property
    def model_key(self) -> str:
        return self._model_key or self.spec.model_key

    def load(self) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            from sentence_transformers import CrossEncoder

            device = resolve_device(self._device_choice)
            if self._local_dir is not None:
                model = CrossEncoder(
                    str(self._local_dir),
                    device=device,
                    max_length=self.spec.max_length,
                    local_files_only=True,
                )
            else:
                model = CrossEncoder(
                    self.spec.name,
                    revision=self.spec.revision,
                    device=device,
                    max_length=self.spec.max_length,
                    local_files_only=self._local_files_only,
                )
            self.device = device
            self._model = model

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        """One relevance logit per passage, in input order. Bounded to MAX_PAIRS."""
        if not passages:
            return []
        if len(passages) > MAX_PAIRS:
            raise ValueError(f"at most {MAX_PAIRS} passages can be reranked at once")
        self.load()
        assert self._model is not None
        scores: Any = self._model.predict(
            [(query, p) for p in passages],
            batch_size=self._batch_size,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return [float(s) for s in scores.reshape(-1).tolist()]
