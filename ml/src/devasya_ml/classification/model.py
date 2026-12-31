"""Content-type classifier: a pretrained Transformer encoder, mean pooling and a linear head.

Artifact directory (``ml/artifacts/classification/<version>/``)::

    artifact.json        ModelArtifact (weights_sha256 = sha256 of model.safetensors)
    train_config.json    ClassifierTrainConfig
    labels.json          {"labels": [...], "max_length": N, "pooling": "mean"}
    config.json          encoder (Hugging Face) configuration
    tokenizer files
    model.safetensors    full state dict: ``encoder.*`` and ``head.*``

``ContentTypeClassifier`` loads it for inference (synchronous; async callers run it in a
worker thread). torch / transformers are imported only on ``load()``.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from devasya_ml._device import DeviceChoice, resolve_device
from devasya_ml.registry import ArtifactRecord, require_valid

if TYPE_CHECKING:  # pragma: no cover
    import torch

LABELS_FILE = "labels.json"
WEIGHTS_FILE = "model.safetensors"
MAX_BATCH = 64


@dataclass(frozen=True, slots=True)
class Prediction:
    label: str
    confidence: float
    scores: dict[str, float]  # softmax probability per label


def build_module(encoder: Any, num_labels: int, dropout: float) -> Any:
    """``encoder`` (a transformers ``AutoModel``) + mean pooling + dropout + linear head."""
    from torch import nn

    class EncoderClassifier(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.encoder = encoder
            self.dropout = nn.Dropout(dropout)
            self.head = nn.Linear(int(encoder.config.hidden_size), num_labels)

        def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> torch.Tensor:
            hidden = self.encoder(input_ids=input_ids, attention_mask=attention_mask)[0]
            mask = attention_mask.unsqueeze(-1).to(hidden.dtype)
            pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
            logits: torch.Tensor = self.head(self.dropout(pooled))
            return logits

    return EncoderClassifier()


def read_labels(directory: Path) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads((directory / LABELS_FILE).read_text())
    if not payload.get("labels"):
        raise ValueError("labels.json has no labels")
    return payload


class ContentTypeClassifier:
    """Batch inference over a verified classification artifact."""

    def __init__(
        self,
        artifact_dir: Path,
        *,
        device: DeviceChoice = "cpu",
        batch_size: int = 16,
        verify: bool = True,
    ) -> None:
        self.artifact_dir = Path(artifact_dir)
        self._device_choice = device
        self._batch_size = max(1, min(batch_size, MAX_BATCH))
        self._verify = verify
        self._lock = threading.Lock()
        self._model: Any = None
        self._tokenizer: Any = None
        self.device: str | None = None
        meta = read_labels(self.artifact_dir)
        self.labels: tuple[str, ...] = tuple(meta["labels"])
        self.max_length = int(meta.get("max_length", 256))
        self.record: ArtifactRecord | None = None

    @property
    def model_key(self) -> str:
        if self.record is not None and self.record.model_key:
            return self.record.model_key
        artifact = json.loads((self.artifact_dir / "artifact.json").read_text())
        return f"{artifact['name']}@{artifact['version']}"

    def load(self) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            from safetensors.torch import load_file
            from transformers import AutoConfig, AutoModel, AutoTokenizer

            if self._verify:
                self.record = require_valid(self.artifact_dir, task="classification")
            device = resolve_device(self._device_choice)
            config = AutoConfig.from_pretrained(str(self.artifact_dir), local_files_only=True)
            encoder = AutoModel.from_config(config)  # type: ignore[no-untyped-call]
            module = build_module(encoder, len(self.labels), 0.0)
            state = load_file(str(self.artifact_dir / WEIGHTS_FILE))
            missing, unexpected = module.load_state_dict(state, strict=False)
            # position_ids buffers differ between transformers versions; nothing else may.
            real_missing = [k for k in missing if not k.endswith("position_ids")]
            if real_missing or [k for k in unexpected if not k.endswith("position_ids")]:
                raise RuntimeError("classifier weights do not match the architecture")
            module.to(device)
            module.eval()
            self._tokenizer = AutoTokenizer.from_pretrained(
                str(self.artifact_dir), local_files_only=True
            )
            self._model = module
            self.device = device

    def logits(self, texts: Sequence[str]) -> list[list[float]]:
        import torch

        self.load()
        rows: list[list[float]] = []
        with torch.inference_mode():
            for start in range(0, len(texts), self._batch_size):
                batch = list(texts[start : start + self._batch_size])
                enc = self._tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=self.max_length,
                    return_tensors="pt",
                ).to(self.device)
                out = self._model(enc["input_ids"], enc["attention_mask"])
                rows += out.float().cpu().tolist()
        return rows

    def predict(self, texts: Sequence[str]) -> list[Prediction]:
        if not texts:
            return []
        import torch

        predictions: list[Prediction] = []
        for row in self.logits(texts):
            probs = torch.softmax(torch.tensor(row), dim=-1).tolist()
            best = max(range(len(probs)), key=lambda i: probs[i])
            predictions.append(
                Prediction(
                    label=self.labels[best],
                    confidence=float(probs[best]),
                    scores={label: float(p) for label, p in zip(self.labels, probs, strict=True)},
                )
            )
        return predictions
