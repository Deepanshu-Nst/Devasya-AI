"""Embedding input construction and hashing."""

from __future__ import annotations

import hashlib

from devasya_api.knowledge.text import (
    MAX_EMBEDDING_INPUT_CHARS,
    build_embedding_input,
    content_hash,
)


def test_input_joins_title_heading_and_text() -> None:
    assert build_embedding_input("Title", "H1 / H2", "Body") == "Title\nH1 / H2\nBody"


def test_empty_parts_are_dropped() -> None:
    assert build_embedding_input("", "", "Body") == "Body"
    assert build_embedding_input("Title", "", "Body") == "Title\nBody"
    assert build_embedding_input("", "H1", "Body") == "H1\nBody"


def test_blocks_without_text_get_no_embedding() -> None:
    assert build_embedding_input("Title", "H1", "") is None
    assert build_embedding_input("Title", "H1", "   \n") is None


def test_input_is_bounded() -> None:
    long = build_embedding_input("T", "", "x" * 20000)
    assert long is not None
    assert len(long) == MAX_EMBEDDING_INPUT_CHARS


def test_content_hash_is_sha256_of_the_input() -> None:
    digest = content_hash("Title\nBody")
    assert digest == hashlib.sha256(b"Title\nBody").digest()
    assert len(digest) == 32
    assert content_hash("a") != content_hash("b")
