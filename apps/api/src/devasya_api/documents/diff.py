"""Preview diff: a snapshot plus document operations -> ``DiffEntry`` list.

The preview is a best-effort simulation for the approval UI (what the page will look like).
The authoritative check happens in collab at apply time against the live document.
``check_operations`` reports, per operation, the conflicts collab would raise, so a stale
proposal is rejected early with a precise reason.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from devasya_api.documents.models import ApplyConflict, SnapshotBlock
from devasya_api.domain.changesets import BlockSpec, BlockView, DiffEntry

VIEW_TEXT_LIMIT = 2000
MAX_DIFF_ENTRIES = 300
CONTEXT_BLOCKS = 1


@dataclass(slots=True)
class _Row:
    view: BlockView
    kind: str = "unchanged"  # unchanged | added | removed | changed
    before: BlockView | None = None
    fingerprint: str | None = None


def _clip(text: str) -> str:
    return text if len(text) <= VIEW_TEXT_LIMIT else text[: VIEW_TEXT_LIMIT - 1] + "…"


def view_of_snapshot(block: SnapshotBlock) -> BlockView:
    return BlockView(
        block_id=block.block_id,
        type=block.type,
        text=_clip(block.text),
        depth=block.depth,
        props=dict(block.props),
    )


def views_of_specs(blocks: Sequence[BlockSpec], depth: int = 0) -> list[BlockView]:
    """Flatten a tree of new blocks (document order, children after their parent)."""
    out: list[BlockView] = []
    for block in blocks:
        props = block.props.model_dump(exclude_none=True) if block.props else {}
        out.append(
            BlockView(
                block_id=block.id, type=block.type, text=_clip(block.text), depth=depth, props=props
            )
        )
        out.extend(views_of_specs(block.children, depth + 1))
    return out


def diff_for_new_blocks(blocks: Sequence[BlockSpec]) -> list[DiffEntry]:
    entries = [DiffEntry(kind="added", after=v) for v in views_of_specs(blocks)]
    return entries[:MAX_DIFF_ENTRIES]


def _subtree_end(rows: list[_Row], index: int) -> int:
    depth = rows[index].view.depth
    end = index + 1
    while end < len(rows) and rows[end].view.depth > depth:
        end += 1
    return end


def _find(rows: list[_Row], block_id: str) -> int | None:
    for i, row in enumerate(rows):
        if row.kind != "removed" and row.view.block_id == block_id:
            return i
    return None


def check_operations(
    blocks: Sequence[SnapshotBlock], operations: Iterable[dict[str, Any]]
) -> list[ApplyConflict]:
    """Conflicts the operations would hit against ``blocks`` (empty list = consistent)."""
    existing = {b.block_id: b for b in blocks}
    removed: set[str] = set()
    conflicts: list[ApplyConflict] = []
    for index, op in enumerate(operations):
        kind = op.get("op")
        if kind == "insert_blocks":
            position = op.get("position", {})
            anchor = position.get("after_block_id") or position.get("before_block_id")
            if anchor is not None and (anchor not in existing or anchor in removed):
                conflicts.append(
                    ApplyConflict(index=index, block_id=anchor, reason="anchor_missing")
                )
            for new_id in _spec_ids(op.get("blocks", [])):
                if new_id in existing:
                    conflicts.append(
                        ApplyConflict(index=index, block_id=new_id, reason="duplicate_id")
                    )
                else:
                    existing[new_id] = SnapshotBlock(
                        block_id=new_id, type="paragraph", fingerprint="new"
                    )
        elif kind in ("update_block", "delete_block"):
            block_id = str(op.get("block_id"))
            target = existing.get(block_id)
            if target is None or block_id in removed:
                conflicts.append(ApplyConflict(index=index, block_id=block_id, reason="missing"))
            elif target.fingerprint != op.get("expected_fingerprint"):
                conflicts.append(ApplyConflict(index=index, block_id=block_id, reason="changed"))
            if kind == "delete_block":
                removed.add(block_id)
    return conflicts


def _spec_ids(blocks: Iterable[dict[str, Any]]) -> list[str]:
    ids: list[str] = []
    for block in blocks:
        ids.append(str(block.get("id")))
        ids.extend(_spec_ids(block.get("children", [])))
    return ids


def preview_diff(
    blocks: Sequence[SnapshotBlock], operations: Iterable[dict[str, Any]]
) -> tuple[list[DiffEntry], bool]:
    """Simulate the operations on the snapshot. Returns ``(entries, truncated)``.

    Unchanged blocks are kept only as context (one block around each change).
    """
    rows = [_Row(view_of_snapshot(b), fingerprint=b.fingerprint) for b in blocks]
    for op in operations:
        kind = op.get("op")
        if kind == "insert_blocks":
            _simulate_insert(rows, op)
        elif kind == "update_block":
            _simulate_update(rows, op)
        elif kind == "delete_block":
            _simulate_delete(rows, op)
        # ``restore`` and anything else: not simulated (never shown, see public_operations).
    return _entries(rows)


def _simulate_insert(rows: list[_Row], op: dict[str, Any]) -> None:
    position = op.get("position", {})
    base_depth = 0
    if "after_block_id" in position:
        idx = _find(rows, position["after_block_id"])
        if idx is None:
            return
        at = _subtree_end(rows, idx)
        base_depth = rows[idx].view.depth
    elif "before_block_id" in position:
        idx = _find(rows, position["before_block_id"])
        if idx is None:
            return
        at = idx
        base_depth = rows[idx].view.depth
    elif position.get("at") == "start":
        at = 0
    else:
        at = len(rows)
    specs = [BlockSpec.model_validate(b) for b in op.get("blocks", [])]
    new_rows = [_Row(v, kind="added") for v in views_of_specs(specs, base_depth)]
    rows[at:at] = new_rows


def _simulate_update(rows: list[_Row], op: dict[str, Any]) -> None:
    idx = _find(rows, str(op.get("block_id")))
    if idx is None:
        return
    row = rows[idx]
    patch = op.get("block", {})
    props = dict(row.view.props)
    if patch.get("props"):
        props.update({k: v for k, v in patch["props"].items() if v is not None})
    after = BlockView(
        block_id=row.view.block_id,
        type=patch.get("type") or row.view.type,
        text=_clip(str(patch.get("text", row.view.text))),
        depth=row.view.depth,
        props=props,
    )
    if row.kind == "added":
        row.view = after
        return
    row.before = row.before or row.view
    row.view = after
    row.kind = "changed"


def _simulate_delete(rows: list[_Row], op: dict[str, Any]) -> None:
    idx = _find(rows, str(op.get("block_id")))
    if idx is None:
        return
    end = _subtree_end(rows, idx)
    for i in range(idx, end):
        if rows[i].kind == "added":
            continue
        rows[i].before = rows[i].before or rows[i].view
        rows[i].kind = "removed"
    # An added block that is deleted again simply disappears.
    rows[idx:end] = [r for r in rows[idx:end] if r.kind != "added"]


def _entries(rows: list[_Row]) -> tuple[list[DiffEntry], bool]:
    changed = [i for i, r in enumerate(rows) if r.kind != "unchanged"]
    keep: set[int] = set()
    for i in changed:
        keep.update(range(max(0, i - CONTEXT_BLOCKS), min(len(rows), i + CONTEXT_BLOCKS + 1)))
    out: list[DiffEntry] = []
    for i in sorted(keep):
        row = rows[i]
        if row.kind == "added":
            out.append(DiffEntry(kind="added", after=row.view))
        elif row.kind == "removed":
            out.append(DiffEntry(kind="removed", before=row.before or row.view))
        elif row.kind == "changed":
            out.append(DiffEntry(kind="changed", before=row.before, after=row.view))
        else:
            out.append(DiffEntry(kind="unchanged", after=row.view))
    truncated = len(out) > MAX_DIFF_ENTRIES
    return out[:MAX_DIFF_ENTRIES], truncated
