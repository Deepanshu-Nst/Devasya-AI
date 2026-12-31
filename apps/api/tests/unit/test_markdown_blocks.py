"""Markdown subset -> BlockSpec conversion (contract section 2)."""

from __future__ import annotations

import uuid

import pytest

from devasya_api.documents.markdown import (
    MAX_MARKDOWN_BLOCKS,
    MarkdownError,
    chunk_insert_ops,
    markdown_to_blocks,
    reassign_ids,
)
from devasya_api.domain.changesets import AfterPosition, AtPosition


def kinds(markdown: str) -> list[tuple[str, str]]:
    return [(b.type, b.text) for b in markdown_to_blocks(markdown)]


def test_every_supported_construct() -> None:
    md = """# Title
## Section
### Sub
#### Deeper clamps to level three

Plain paragraph
continues here.

- bullet one
* bullet two
1. first
2) second
- [ ] todo
- [x] done
> quoted line
> second line

```python
x = 1

y = 2
```
After code.
"""
    blocks = markdown_to_blocks(md)
    got = [(b.type, b.text) for b in blocks]
    assert got == [
        ("heading", "Title"),
        ("heading", "Section"),
        ("heading", "Sub"),
        ("heading", "Deeper clamps to level three"),
        ("paragraph", "Plain paragraph continues here."),
        ("bulletListItem", "bullet one"),
        ("bulletListItem", "bullet two"),
        ("numberedListItem", "first"),
        ("numberedListItem", "second"),
        ("checkListItem", "todo"),
        ("checkListItem", "done"),
        ("quote", "quoted line\nsecond line"),
        ("codeBlock", "x = 1\n\ny = 2"),
        ("paragraph", "After code."),
    ]
    assert [b.props.level for b in blocks[:4] if b.props] == [1, 2, 3, 3]
    assert blocks[9].props is not None
    assert blocks[9].props.checked is False
    assert blocks[10].props is not None
    assert blocks[10].props.checked is True
    assert blocks[12].props is not None
    assert blocks[12].props.language == "python"


def test_ids_are_fresh_uuid4_and_unique() -> None:
    blocks = markdown_to_blocks("a\n\nb\n\n- c")
    ids = [b.id for b in blocks]
    assert len(set(ids)) == 3
    assert all(uuid.UUID(i).version == 4 for i in ids)
    again = markdown_to_blocks("a\n\nb\n\n- c")
    assert {b.id for b in again}.isdisjoint(ids)


def test_nested_list_items_become_children() -> None:
    blocks = markdown_to_blocks("- parent\n  - child\n    - grandchild\n- next")
    assert [b.text for b in blocks] == ["parent", "next"]
    assert blocks[0].children[0].text == "child"
    assert blocks[0].children[0].children[0].text == "grandchild"


def test_nesting_is_capped_at_three_levels() -> None:
    md = "\n".join("  " * level + f"- l{level}" for level in range(7))
    block = markdown_to_blocks(md)
    depth = 0
    node = block[0]
    while node.children:
        node = node.children[0]
        depth += 1
    assert depth <= 3


def test_unterminated_fence_runs_to_the_end_and_empty_input_is_empty() -> None:
    assert kinds("```\nabc\ndef") == [("codeBlock", "abc\ndef")]
    assert markdown_to_blocks("") == []
    assert markdown_to_blocks("\n\n   \n") == []


def test_inline_markup_and_html_stay_plain_text() -> None:
    (block,) = markdown_to_blocks("**bold** [link](http://x) <script>alert(1)</script>")
    assert block.type == "paragraph"
    assert block.text == "**bold** [link](http://x) <script>alert(1)</script>"


def test_limits_raise_markdown_error() -> None:
    with pytest.raises(MarkdownError):
        markdown_to_blocks("x" * 20001)
    with pytest.raises(MarkdownError):
        markdown_to_blocks("\n\n".join("p" for _ in range(MAX_MARKDOWN_BLOCKS + 1)))


def test_chunking_splits_at_200_and_chains_anchors() -> None:
    blocks = markdown_to_blocks("\n\n".join(f"p{i}" for i in range(450)))
    ops = chunk_insert_ops(AtPosition(at="end"), blocks)
    assert [len(op.blocks) for op in ops] == [200, 200, 50]
    assert ops[0].position == AtPosition(at="end")
    assert ops[1].position == AfterPosition(after_block_id=ops[0].blocks[-1].id)
    assert ops[2].position == AfterPosition(after_block_id=ops[1].blocks[-1].id)


def test_reassign_ids_replaces_every_id_in_the_tree() -> None:
    blocks = markdown_to_blocks("- a\n  - b")
    fresh = reassign_ids(blocks)
    assert fresh[0].id != blocks[0].id
    assert fresh[0].children[0].id != blocks[0].children[0].id
    assert fresh[0].children[0].text == "b"
