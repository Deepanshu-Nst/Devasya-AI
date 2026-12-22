"""Content-type classifier adapter (M6, docs/architecture/model-registry.md).

``build_classifier(settings)`` returns ``None`` when ``CLASSIFIER_ARTIFACT_DIR`` is unset or
the artifact is invalid (missing, wrong task, checksum mismatch, unexpected labels; a warning
is logged). Callers then skip classification: there is no heuristic or placeholder output.

The model (``devasya_ml.classification.model.ContentTypeClassifier``: a fine-tuned
Transformer encoder with a linear head) is synchronous and CPU bound. ``classify`` runs it in
a worker thread behind a semaphore, so the event loop is never blocked and concurrent
inference is bounded. torch is imported only when the model is first used.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from devasya_api.core.config import Settings
from devasya_api.knowledge.errors import ProviderUnavailableError
from devasya_api.knowledge.providers import verified_artifact

if TYPE_CHECKING:  # pragma: no cover
    from devasya_ml.classification.model import ContentTypeClassifier

CONTENT_TYPES: tuple[str, ...] = (
    "decision",
    "task_list",
    "meeting_notes",
    "status_update",
    "idea",
    "reference",
    "question",
    "profile",
)
MAX_TEXTS = 64
MAX_CHARS = 4000  # per text; the model truncates to its token limit anyway
_logger = logging.getLogger("devasya_api.knowledge.classifier")


@dataclass(frozen=True, slots=True)
class Prediction:
    label: str
    confidence: float
    scores: dict[str, float]


class ContentClassifier(Protocol):
    @property
    def version(self) -> str: ...

    async def classify(self, texts: Sequence[str]) -> list[Prediction]: ...


class LocalContentClassifier:
    """Thread-offloaded, concurrency-bounded wrapper around a verified artifact."""

    def __init__(self, inner: ContentTypeClassifier, *, max_concurrency: int = 1) -> None:
        self._inner = inner
        self._semaphore = asyncio.Semaphore(max_concurrency)

    @property
    def version(self) -> str:
        """``<name>@<version>`` of the artifact (stored as ``kg_page_state`` model version)."""
        return self._inner.model_key

    async def load(self) -> None:
        """Load weights now (worker startup)."""
        async with self._semaphore:
            await asyncio.to_thread(self._inner.load)

    async def classify(self, texts: Sequence[str]) -> list[Prediction]:
        if not texts:
            return []
        if len(texts) > MAX_TEXTS:
            raise ValueError(f"at most {MAX_TEXTS} texts per call")
        batch = [text[:MAX_CHARS] for text in texts]
        async with self._semaphore:
            raw = await asyncio.to_thread(self._inner.predict, batch)
        if len(raw) != len(batch):
            raise ProviderUnavailableError("classifier returned a wrong number of predictions")
        out: list[Prediction] = []
        for p in raw:
            if p.label not in CONTENT_TYPES or not math.isfinite(p.confidence):
                raise ProviderUnavailableError("classifier returned an invalid prediction")
            out.append(Prediction(p.label, p.confidence, dict(p.scores)))
        return out


def build_classifier(settings: Settings) -> LocalContentClassifier | None:
    """Classifier for ``settings.classifier_artifact_dir`` or ``None`` (unset / invalid)."""
    directory = settings.classifier_artifact_dir
    if directory is None:
        return None
    if verified_artifact(directory, "classification") is None:
        return None  # warning already logged
    from devasya_ml.classification.model import ContentTypeClassifier

    try:
        inner = ContentTypeClassifier(
            directory, device=settings.classifier_device, batch_size=16, verify=True
        )
    except (OSError, ValueError, KeyError) as exc:
        _logger.warning(
            "classifier artifact rejected; classification disabled",
            extra={"artifact": directory.name, "error_class": type(exc).__name__},
        )
        return None
    if tuple(inner.labels) != CONTENT_TYPES:
        _logger.warning(
            "classifier artifact rejected; classification disabled",
            extra={"artifact": directory.name, "problem": "unexpected label set"},
        )
        return None
    return LocalContentClassifier(inner, max_concurrency=settings.embedding_max_concurrency)
