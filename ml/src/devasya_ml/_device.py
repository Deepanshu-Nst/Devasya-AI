"""Torch device selection shared by the Bi-Encoder and the Cross-Encoder."""

from __future__ import annotations

from typing import Literal

DeviceChoice = Literal["auto", "cpu", "mps", "cuda"]


def resolve_device(choice: DeviceChoice) -> str:
    """Return a concrete torch device. ``auto`` prefers CUDA, then Apple MPS, then CPU.

    An explicit device that is unavailable raises instead of silently falling back.
    """
    import torch  # heavy import, only when a model is actually loaded

    if choice == "cpu":
        return "cpu"
    if choice == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA requested but not available")
        return "cuda"
    if choice == "mps":
        if not torch.backends.mps.is_available():
            raise RuntimeError("MPS requested but not available")
        return "mps"
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"
