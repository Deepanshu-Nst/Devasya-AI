"""Local Bi-Encoder inference with sentence-transformers.

The heavy libraries (torch, sentence-transformers) are imported only when the model is
loaded, so importing this module is cheap. Calls are synchronous and CPU/GPU bound: async
callers must run them in a worker thread (``asyncio.to_thread``) and bound concurrency.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from devasya_ml._device import DeviceChoice, resolve_device
from devasya_ml.embeddings.spec import EmbeddingModelSpec

if TYPE_CHECKING:  # pragma: no cover
    from sentence_transformers import SentenceTransformer


class Embedder(Protocol):
    """Document and query embedding with a fixed model key and dimension."""

    @property
    def model_key(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class BiEncoder:
    """sentence-transformers Bi-Encoder pinned to an exact model revision."""

    def __init__(
        self,
        spec: EmbeddingModelSpec,
        *,
        device: DeviceChoice = "auto",
        batch_size: int = 32,
        local_files_only: bool = False,
        local_dir: Path | None = None,
        model_key: str | None = None,
    ) -> None:
        """``local_dir`` loads a fine-tuned artifact directory instead of the hub revision
        (``spec`` still defines dimensions, normalisation and the query instruction);
        ``model_key`` then names it (``<name>@<version>``)."""
        self.spec = spec
        self._local_dir = local_dir
        self._model_key = model_key
        self._device_choice = device
        self._batch_size = batch_size
        self._local_files_only = local_files_only
        self._model: SentenceTransformer | None = None
        self._lock = threading.Lock()
        self.device: str | None = None

    @property
    def model_key(self) -> str:
        return self._model_key or self.spec.model_key

    @property
    def dimensions(self) -> int:
        return self.spec.dimensions

    def load(self) -> None:
        """Load weights once (thread-safe). Raises if the model cannot be loaded."""
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            from sentence_transformers import SentenceTransformer

            device = resolve_device(self._device_choice)
            if self._local_dir is not None:
                model = SentenceTransformer(
                    str(self._local_dir), device=device, local_files_only=True
                )
            else:
                model = SentenceTransformer(
                    self.spec.name,
                    revision=self.spec.revision,
                    device=device,
                    local_files_only=self._local_files_only,
                )
            model.max_seq_length = self.spec.max_seq_length
            actual = (
                model.get_embedding_dimension()
                if hasattr(model, "get_embedding_dimension")
                else model.get_sentence_embedding_dimension()
            )
            if actual != self.spec.dimensions:
                raise RuntimeError(
                    f"model dimension {actual} does not match spec {self.spec.dimensions}"
                )
            model.eval()
            self.device = device
            self._model = model

    def _encode(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        self.load()
        assert self._model is not None
        vectors: Any = self._model.encode(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=self.spec.normalize,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        result: list[list[float]] = vectors.astype("float32").tolist()
        for row in result:
            if len(row) != self.spec.dimensions:
                raise RuntimeError("embedding dimension mismatch")
        return result

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._encode(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._encode([self.spec.query_instruction + text])[0]
