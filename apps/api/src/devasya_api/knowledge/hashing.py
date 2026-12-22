"""Deterministic feature-hashing embedder: a test double, never a real model.

Tokens (lower-cased word characters) and their bigrams are hashed with blake2b into a
384-dimensional signed bag-of-features vector, then L2-normalised. Texts that share words
get a positive cosine similarity, which is enough to exercise ranking in tests without
loading torch. Development/test only (the settings validator refuses it elsewhere).
"""

from __future__ import annotations

import hashlib
import itertools
import math
import re
from collections.abc import Sequence

HASH_MODEL_KEY = "hash-test-double@v1"
HASH_MODEL_NAME = "hash-test-double"
HASH_MODEL_REVISION = "v1"
HASH_DIMENSIONS = 384

_TOKEN = re.compile(r"\w+", re.UNICODE)


class HashEmbedder:
    """Synchronous embedder implementing the same protocol as the real Bi-Encoder."""

    def __init__(self, dimensions: int = HASH_DIMENSIONS) -> None:
        self._dimensions = dimensions

    @property
    def model_key(self) -> str:
        return HASH_MODEL_KEY

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def _vector(self, text: str) -> list[float]:
        tokens = _TOKEN.findall(text.lower())
        features = [*tokens, *(f"{a} {b}" for a, b in itertools.pairwise(tokens))]
        vector = [0.0] * self._dimensions
        for feature in features:
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self._dimensions
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(x * x for x in vector))
        if norm == 0.0:
            # No features (empty or symbol-only text): a fixed unit vector, never zeros.
            vector[0] = 1.0
            return vector
        return [x / norm for x in vector]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)
