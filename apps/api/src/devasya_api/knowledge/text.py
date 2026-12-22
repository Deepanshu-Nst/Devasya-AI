"""Embedding input construction (contract section 5)."""

from __future__ import annotations

import hashlib

# Input is truncated before hashing/embedding. The model truncates at its own token limit
# (512); this only bounds memory for pathological 20k-character blocks.
MAX_EMBEDDING_INPUT_CHARS = 4000


def build_embedding_input(page_title: str, heading_context: str, text: str) -> str | None:
    """``"{title}\\n{heading_context}\\n{text}"`` with empty parts dropped.

    Returns ``None`` for blocks without text: they get no embedding.
    """
    body = text.strip()
    if not body:
        return None
    parts = [part for part in (page_title.strip(), heading_context.strip(), body) if part]
    return "\n".join(parts)[:MAX_EMBEDDING_INPUT_CHARS]


def content_hash(embedding_input: str) -> bytes:
    """sha256 of the embedding input (32 bytes, the ``block_embeddings.content_hash``)."""
    return hashlib.sha256(embedding_input.encode("utf-8")).digest()
