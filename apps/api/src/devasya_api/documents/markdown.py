"""Markdown subset to ``BlockSpec`` list (contract section 2).

Supported: ``#``/``##``/``###`` headings (deeper levels clamp to 3), ``- ``/``* `` bullets,
``1. `` numbered items, ``- [ ]``/``- [x]`` checklists, ``> `` quotes, fenced code blocks
(```` ```lang ````) and paragraphs. List items indented by two spaces (or a tab) per level
become children of the previous shallower item (up to depth 3). Inline marks (bold, links)
are not interpreted: text is stored as plain text, exactly as written. Every block gets a
fresh uuid4 id.
"""

from __future__ import annotations

import re
from uuid import uuid4

from devasya_api.domain.changesets import (
    MAX_BLOCK_DEPTH,
    MAX_BLOCK_TEXT,
    MAX_INSERT_BLOCKS,
    AfterPosition,
    AtPosition,
    BlockProps,
    BlockSpec,
    InsertBlocksOp,
    Position,
)

MAX_MARKDOWN_BLOCKS = 600

_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_CHECK = re.compile(r"^([-*+])\s+\[([ xX])\]\s+(.*)$")
_BULLET = re.compile(r"^([-*+])\s+(.*)$")
_NUMBERED = re.compile(r"^(\d{1,9})[.)]\s+(.*)$")
_QUOTE = re.compile(r"^>\s?(.*)$")
_FENCE = re.compile(r"^```\s*([A-Za-z0-9_+#.-]{0,64})\s*$")


class MarkdownError(ValueError):
    """The markdown is outside the supported limits (message is safe to show)."""


def _new(block_type: str, text: str, props: BlockProps | None = None) -> BlockSpec:
    if len(text) > MAX_BLOCK_TEXT:
        raise MarkdownError(f"a block exceeds {MAX_BLOCK_TEXT} characters")
    return BlockSpec(id=str(uuid4()), type=block_type, props=props, text=text)


def _indent_level(line: str) -> tuple[int, str]:
    expanded = line.replace("\t", "  ")
    stripped = expanded.lstrip(" ")
    return (len(expanded) - len(stripped)) // 2, stripped


def markdown_to_blocks(markdown: str) -> list[BlockSpec]:
    """Convert; raises :class:`MarkdownError` when limits are exceeded."""
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[BlockSpec] = []
    # Stack of (level, block) for nesting list items.
    stack: list[tuple[int, BlockSpec]] = []
    paragraph: list[str] = []
    quote: list[str] = []
    count = 0

    def add(block: BlockSpec, level: int | None = None) -> None:
        nonlocal count
        count += 1
        if count > MAX_MARKDOWN_BLOCKS:
            raise MarkdownError(f"content has more than {MAX_MARKDOWN_BLOCKS} blocks")
        if level is None:
            stack.clear()
            out.append(block)
            return
        while stack and stack[-1][0] >= level:
            stack.pop()
        if stack and len(stack) <= MAX_BLOCK_DEPTH:
            stack[-1][1].children.append(block)
        else:
            stack.clear()
            out.append(block)
        stack.append((level, block))

    def flush() -> None:
        if paragraph:
            add(_new("paragraph", " ".join(paragraph)))
            paragraph.clear()
        if quote:
            add(_new("quote", "\n".join(quote)))
            quote.clear()

    i = 0
    while i < len(lines):
        raw = lines[i].rstrip()
        i += 1
        fence = _FENCE.match(raw.strip()) if raw.lstrip().startswith("```") else None
        if fence is not None:
            flush()
            code: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i].rstrip("\r"))
                i += 1
            i += 1  # closing fence (or end of input)
            language = fence.group(1) or None
            add(
                _new(
                    "codeBlock",
                    "\n".join(code),
                    BlockProps(language=language) if language else None,
                )
            )
            continue
        if not raw.strip():
            flush()
            continue
        level, body = _indent_level(raw)
        check = _CHECK.match(body)
        bullet = _BULLET.match(body)
        numbered = _NUMBERED.match(body)
        heading = _HEADING.match(raw.lstrip()) if level == 0 else None
        quoted = _QUOTE.match(body)
        if heading is not None:
            flush()
            depth = min(len(heading.group(1)), 3)
            add(_new("heading", heading.group(2).strip(), BlockProps(level=depth)))
        elif check is not None and check.group(3).strip():
            flush()
            checked = check.group(2).lower() == "x"
            add(
                _new("checkListItem", check.group(3).strip(), BlockProps(checked=checked)),
                min(level, MAX_BLOCK_DEPTH),
            )
        elif bullet is not None and bullet.group(2).strip():
            flush()
            add(_new("bulletListItem", bullet.group(2).strip()), min(level, MAX_BLOCK_DEPTH))
        elif numbered is not None and numbered.group(2).strip():
            flush()
            add(_new("numberedListItem", numbered.group(2).strip()), min(level, MAX_BLOCK_DEPTH))
        elif quoted is not None and level == 0:
            if paragraph:
                add(_new("paragraph", " ".join(paragraph)))
                paragraph.clear()
            if quoted.group(1).strip():
                quote.append(quoted.group(1).strip())
        else:
            if quote:
                add(_new("quote", "\n".join(quote)))
                quote.clear()
            paragraph.append(raw.strip())
    flush()
    return out


def chunk_insert_ops(position: Position, blocks: list[BlockSpec]) -> list[InsertBlocksOp]:
    """Split into ``insert_blocks`` operations of at most 200 top-level blocks each.

    Later chunks are anchored after the last block of the previous chunk, so the original
    order is kept for every kind of starting position.
    """
    ops: list[InsertBlocksOp] = []
    chunks = [blocks[i : i + MAX_INSERT_BLOCKS] for i in range(0, len(blocks), MAX_INSERT_BLOCKS)]
    for index, chunk in enumerate(chunks):
        where = position if index == 0 else AfterPosition(after_block_id=chunks[index - 1][-1].id)
        ops.append(InsertBlocksOp(op="insert_blocks", position=where, blocks=chunk))
    return ops


def append_position() -> Position:
    return AtPosition(at="end")


def reassign_ids(blocks: list[BlockSpec]) -> list[BlockSpec]:
    """Fresh uuid4 ids for a tree of blocks (callers never choose ids of inserted blocks)."""
    return [
        BlockSpec(
            id=str(uuid4()),
            type=b.type,
            props=b.props,
            text=b.text,
            children=reassign_ids(b.children),
        )
        for b in blocks
    ]
