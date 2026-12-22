"""Classic link-prediction heuristics on the training (message-passing) graph."""

from __future__ import annotations

import math
from collections.abc import Callable

from devasya_ml.graph.data import Edge

Scorer = Callable[[int, int], float]


def adjacency(num_nodes: int, edges: list[Edge]) -> list[set[int]]:
    adj: list[set[int]] = [set() for _ in range(num_nodes)]
    for u, v in edges:
        adj[u].add(v)
        adj[v].add(u)
    return adj


def heuristic_scorers(adj: list[set[int]]) -> dict[str, Scorer]:
    def common_neighbours(u: int, v: int) -> float:
        return float(len(adj[u] & adj[v]))

    def jaccard(u: int, v: int) -> float:
        union = len(adj[u] | adj[v])
        return len(adj[u] & adj[v]) / union if union else 0.0

    def adamic_adar(u: int, v: int) -> float:
        return sum(1 / math.log(len(adj[w])) for w in adj[u] & adj[v] if len(adj[w]) > 1)

    def preferential_attachment(u: int, v: int) -> float:
        return float(len(adj[u]) * len(adj[v]))

    return {
        "common_neighbours": common_neighbours,
        "jaccard": jaccard,
        "adamic_adar": adamic_adar,
        "preferential_attachment": preferential_attachment,
    }
