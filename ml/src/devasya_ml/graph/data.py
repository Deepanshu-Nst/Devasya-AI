"""Knowledge-graph export loading and a leakage-free link-prediction split (pure Python).

Export format (contract section 3, ``python -m devasya_api.graph export``)::

    {"nodes": [{"id", "type", "name"}],
     "edges": [{"source", "target", "type", "status", "confidence"}],
     "meta": {...}}

Link prediction works on the undirected simple graph of usable edges: ``rejected`` and
``deleted`` edges are dropped, self loops removed, parallel edges merged. The split is
deterministic for a seed: a random spanning forest stays in training (no node loses all its
training edges), the remaining edges are shuffled into validation and test. Validation and
test edges are removed from the message-passing graph. Negatives are node pairs that are
not adjacent in the *full* graph.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

USABLE_STATUSES = frozenset({"inferred", "confirmed"})

Edge = tuple[int, int]  # (u, v) with u < v, node indices


class ExportNode(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(min_length=1)
    type: str = Field(min_length=1)
    name: str = ""


class ExportEdge(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source: str
    target: str
    type: str
    status: str = "inferred"
    confidence: float | None = None


class GraphExport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    nodes: list[ExportNode]
    edges: list[ExportEdge]
    meta: dict[str, Any] = Field(default_factory=dict)


@dataclass
class Graph:
    node_ids: list[str]
    node_types: list[str]
    edges: list[Edge]  # undirected, unique, u < v
    edge_types: dict[Edge, str] = field(default_factory=dict)
    sha256: str = ""
    dropped: dict[str, int] = field(default_factory=dict)

    @property
    def num_nodes(self) -> int:
        return len(self.node_ids)

    def type_vocab(self) -> list[str]:
        return sorted(set(self.node_types))


def load_export(path: Path) -> Graph:
    raw = path.read_bytes()
    export = GraphExport.model_validate_json(raw)
    graph = graph_from_export(export)
    graph.sha256 = hashlib.sha256(raw).hexdigest()
    return graph


def graph_from_export(export: GraphExport) -> Graph:
    index: dict[str, int] = {}
    ids: list[str] = []
    types: list[str] = []
    for node in export.nodes:
        if node.id in index:
            raise ValueError("duplicate node id in export")
        index[node.id] = len(ids)
        ids.append(node.id)
        types.append(node.type)
    dropped = {"status": 0, "self_loop": 0, "duplicate": 0, "dangling": 0}
    edges: dict[Edge, str] = {}
    for edge in export.edges:
        if edge.status not in USABLE_STATUSES:
            dropped["status"] += 1
            continue
        if edge.source not in index or edge.target not in index:
            dropped["dangling"] += 1
            continue
        u, v = index[edge.source], index[edge.target]
        if u == v:
            dropped["self_loop"] += 1
            continue
        key = (min(u, v), max(u, v))
        if key in edges:
            dropped["duplicate"] += 1
            continue
        edges[key] = edge.type
    ordered = sorted(edges)
    return Graph(ids, types, ordered, edges, dropped=dropped)


@dataclass
class Split:
    train: list[Edge]
    val: list[Edge]
    test: list[Edge]
    val_neg: list[Edge]
    test_neg: list[Edge]
    full: set[Edge]

    def counts(self) -> dict[str, int]:
        return {
            "train_edges": len(self.train),
            "val_edges": len(self.val),
            "test_edges": len(self.test),
            "val_negatives": len(self.val_neg),
            "test_negatives": len(self.test_neg),
        }


def _find(parent: list[int], x: int) -> int:
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def split_edges(graph: Graph, *, val_frac: float, test_frac: float, seed: int) -> Split:
    rng = random.Random(seed)  # noqa: S311 - reproducible split, not security related
    edges = list(graph.edges)
    rng.shuffle(edges)
    parent = list(range(graph.num_nodes))
    forest: list[Edge] = []
    rest: list[Edge] = []
    for u, v in edges:
        ru, rv = _find(parent, u), _find(parent, v)
        if ru != rv:
            parent[ru] = rv
            forest.append((u, v))
        else:
            rest.append((u, v))
    n_test = min(len(rest), round(len(edges) * test_frac))
    n_val = min(len(rest) - n_test, round(len(edges) * val_frac))
    test, val = rest[:n_test], rest[n_test : n_test + n_val]
    train = sorted(forest + rest[n_test + n_val :])
    full = set(graph.edges)
    used: set[Edge] = set()
    val_neg = sample_negatives(graph.num_nodes, full | used, len(val), rng)
    used |= set(val_neg)
    test_neg = sample_negatives(graph.num_nodes, full | used, len(test), rng)
    return Split(train, sorted(val), sorted(test), val_neg, test_neg, full)


def sample_negatives(n: int, exclude: set[Edge], count: int, rng: random.Random) -> list[Edge]:
    """``count`` distinct non-adjacent node pairs (u < v), deterministic for ``rng``."""
    possible = n * (n - 1) // 2 - len(exclude)
    if count > possible:
        raise ValueError("graph too dense for the requested number of negatives")
    out: list[Edge] = []
    seen = set(exclude)
    while len(out) < count:
        u, v = rng.randrange(n), rng.randrange(n)
        if u == v:
            continue
        key = (min(u, v), max(u, v))
        if key in seen:
            continue
        seen.add(key)
        out.append(key)
    return out


def ranking_candidates(
    split: Split, n: int, edges: list[Edge], per_positive: int, seed: int
) -> list[tuple[Edge, list[Edge]]]:
    """For each positive (u, v): up to ``per_positive`` corrupted tails (u, w), w not adjacent
    to u in the full graph. Used for Hits@K and MRR."""
    rng = random.Random(seed)  # noqa: S311
    out: list[tuple[Edge, list[Edge]]] = []
    for u, v in edges:
        candidates = [
            w for w in range(n) if w not in (u, v) and (min(u, w), max(u, w)) not in split.full
        ]
        chosen = (
            candidates if len(candidates) <= per_positive else rng.sample(candidates, per_positive)
        )
        out.append(((u, v), [(u, w) for w in chosen]))
    return out
