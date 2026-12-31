"""Synthetic knowledge-graph export for graph ML tests (planted communities, typed nodes)."""

from __future__ import annotations

import random
from typing import Any

TYPES = ("person", "project", "page", "concept", "decision")


def synthetic_export(
    *, communities: int = 4, size: int = 12, p_in: float = 0.35, p_out: float = 0.02, seed: int = 7
) -> dict[str, Any]:
    """Nodes grouped into communities; dense inside, sparse across. Not real data."""
    rng = random.Random(seed)
    nodes = [
        {"id": f"n{c}-{i}", "type": TYPES[(i + c) % len(TYPES)], "name": f"Entity {c}.{i}"}
        for c in range(communities)
        for i in range(size)
    ]
    edges = []
    for a in range(len(nodes)):
        for b in range(a + 1, len(nodes)):
            same = a // size == b // size
            if rng.random() < (p_in if same else p_out):
                edges.append(
                    {
                        "source": nodes[a]["id"],
                        "target": nodes[b]["id"],
                        "type": "RELATED_TO",
                        "status": "confirmed" if rng.random() < 0.5 else "inferred",
                        "confidence": 0.8,
                    }
                )
    # rejected / deleted / self-loop / duplicate edges must be ignored by the loader
    edges.append(
        {
            "source": "n0-0",
            "target": "n1-0",
            "type": "MENTIONS",
            "status": "rejected",
            "confidence": 0.1,
        }
    )
    edges.append(
        {
            "source": "n0-1",
            "target": "n2-1",
            "type": "MENTIONS",
            "status": "deleted",
            "confidence": 0.1,
        }
    )
    edges.append(
        {
            "source": "n0-2",
            "target": "n0-2",
            "type": "MENTIONS",
            "status": "inferred",
            "confidence": 0.5,
        }
    )
    return {
        "nodes": nodes,
        "edges": edges,
        "meta": {"synthetic": True, "generator": "tests/graph_fixture.py"},
    }
