# ruff: noqa: E501
"""Tiny authoring format for the synthetic workspace content.

Page body lines (one block each):

``# Title`` ``## Title`` ``### Title``  heading (updates the heading path of what follows)
``- text`` / ``1. text``               list item; two spaces of indent per nesting level
``| a | b |``                          consecutive lines form ONE table block (rows by newline)
``> text``                             quote
``$ command``                          code block
anything else                          paragraph

A trailing ``{tag}`` names the block (key ``<page>.<tag>``); untagged blocks get ``bNN``.
Block text follows the projection rules of the integration contract (inline text only).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from devasya_ml.evaluation.dataset import EvalBlock, EvalPage, EvalQuery

_TAG = re.compile(r"\s*\{([a-z0-9][a-z0-9_-]*)\}\s*$")
_BULLET = re.compile(r"^(\s*)- (.*)$")
_NUMBERED = re.compile(r"^(\s*)\d+\. (.*)$")
_HEADING = re.compile(r"^(#{1,3}) (.*)$")


def _split_tag(line: str) -> tuple[str, str | None]:
    match = _TAG.search(line)
    return (line[: match.start()], match.group(1)) if match else (line, None)


def page(key: str, title: str, area: str, body: str) -> EvalPage:
    blocks: list[EvalBlock] = []
    path: list[tuple[int, str]] = []  # (level, text)
    stack: list[tuple[int, str]] = []  # (depth, key) of open list items
    table: list[str] = []
    table_tag: str | None = None
    counter = 0

    def add(
        block_type: str,
        text: str,
        tag: str | None,
        depth: int = 0,
        parent: str | None = None,
        keep_lines: bool = False,
    ) -> str:
        nonlocal counter
        counter += 1
        block_key = f"{key}.{tag or f'b{counter:02d}'}"
        blocks.append(
            EvalBlock(
                key=block_key,
                block_type=block_type,
                text=text if keep_lines else " ".join(text.split()),
                heading_path=tuple(t for _, t in path),
                depth=depth,
                parent_key=parent,
            )
        )
        return block_key

    def flush_table() -> None:
        nonlocal table, table_tag
        if table:
            rows = [" | ".join(c.strip() for c in r.strip("|").split("|")) for r in table]
            add("table", "\n".join(rows), table_tag, keep_lines=True)
            table, table_tag = [], None

    for raw in body.strip("\n").splitlines():
        if not raw.strip():
            continue
        if raw.lstrip().startswith("|"):
            line, tag = _split_tag(raw.rstrip())
            table.append(line.strip())
            table_tag = table_tag or tag
            continue
        flush_table()
        line, tag = _split_tag(raw.rstrip())
        if m := _HEADING.match(line):
            level = len(m.group(1))
            while path and path[-1][0] >= level:
                path.pop()
            stack.clear()
            add("heading", m.group(2), tag)
            path.append((level, " ".join(m.group(2).split())))
        elif (m := _BULLET.match(line)) or (m := _NUMBERED.match(line)):
            depth = len(m.group(1)) // 2
            while stack and stack[-1][0] >= depth:
                stack.pop()
            parent = stack[-1][1] if stack else None
            if depth and parent is None:
                raise ValueError(f"{key}: nested item without parent: {line[:40]}")
            kind = "bulletListItem" if _BULLET.match(line) else "numberedListItem"
            stack.append((depth, add(kind, m.group(2), tag, depth, parent)))
        elif line.startswith("> "):
            stack.clear()
            add("quote", line[2:], tag)
        elif line.startswith("$ "):
            stack.clear()
            add("codeBlock", line[2:], tag)
        else:
            stack.clear()
            add("paragraph", line, tag)
    flush_table()
    return EvalPage(key=key, title=title, area=area, blocks=tuple(blocks))


@dataclass(frozen=True)
class Q:
    """Query authoring record. ``rel`` is ``"page.tag:2 page.tag:1"`` (grade defaults to 2)."""

    type: str
    text: str
    rel: str = ""
    note: str = ""


@dataclass
class Corpus:
    pages: list[EvalPage] = field(default_factory=list)
    queries: list[Q] = field(default_factory=list)


def build_queries(queries: list[Q], prefix: str) -> tuple[EvalQuery, ...]:
    out: list[EvalQuery] = []
    for number, q in enumerate(queries, start=1):
        grades: dict[str, int] = {}
        for item in q.rel.split():
            key, _, grade = item.partition(":")
            grades[key] = int(grade or 2)
        pages = tuple(sorted({key.split(".", 1)[0] for key in grades}))
        out.append(
            EvalQuery(
                id=f"{prefix}-{number:03d}",
                type=q.type,
                text=q.text,
                relevant_blocks=grades,
                relevant_pages=pages,
                expected_citations=tuple(k for k, g in grades.items() if g == 2),
                answerable=bool(grades),
                notes=q.note,
            )
        )
    return tuple(out)
