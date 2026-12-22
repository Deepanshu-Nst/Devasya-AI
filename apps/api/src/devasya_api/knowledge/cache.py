"""Bounded LRU cache for query embeddings.

Keys are ``(model_key, query)`` only: no workspace, user or document data. Values are
vectors of the query text itself.
"""

from __future__ import annotations

from collections import OrderedDict


class QueryEmbeddingCache:
    def __init__(self, max_entries: int = 1024) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be positive")
        self._max = max_entries
        self._items: OrderedDict[tuple[str, str], list[float]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._items)

    def get(self, model_key: str, query: str) -> list[float] | None:
        key = (model_key, query)
        vector = self._items.get(key)
        if vector is None:
            return None
        self._items.move_to_end(key)
        return list(vector)

    def put(self, model_key: str, query: str, vector: list[float]) -> None:
        key = (model_key, query)
        self._items[key] = list(vector)
        self._items.move_to_end(key)
        while len(self._items) > self._max:
            self._items.popitem(last=False)
