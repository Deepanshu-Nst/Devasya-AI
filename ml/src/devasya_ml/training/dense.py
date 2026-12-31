"""Exact dense retrieval over a dataset split (no database): encode blocks, rank by cosine.

Used for validation during Bi-Encoder fine-tuning and for the base vs fine-tuned comparison
on the eval split. Block passages use the API's embedding input layout (title, heading
context, text); queries get the model's query instruction.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from devasya_ml.evaluation.dataset import EvalDataset, EvalQuery
from devasya_ml.evaluation.metrics import mean_metrics, query_metrics
from devasya_ml.training.data import passage_text

EncodeFn = Callable[[Sequence[str]], Any]  # texts -> (n, d) array of L2-normalised rows


@dataclass(frozen=True, slots=True)
class DenseRun:
    per_query: dict[str, dict[str, float]]  # query id -> metrics (answerable queries only)
    overall: dict[str, float]
    by_type: dict[str, dict[str, float]]
    latencies_ms: list[float]  # per query: query embedding + exact search
    first_relevant_rank: dict[str, int | None]
    index_seconds: float


def block_passages(dataset: EvalDataset) -> tuple[list[str], list[str]]:
    titles = dataset.page_titles()
    blocks = dataset.blocks()
    keys = [b.key for b in blocks]
    texts = [passage_text(titles[b.page_key], " / ".join(b.heading_path), b.text) for b in blocks]
    return keys, texts


def evaluate_dense(
    dataset: EvalDataset,
    queries: Sequence[EvalQuery],
    *,
    encode_documents: EncodeFn,
    encode_query: EncodeFn,
) -> DenseRun:
    """Rank all blocks of ``dataset`` for each answerable query; one query at a time."""
    import numpy as np

    keys, texts = block_passages(dataset)
    started = time.perf_counter()
    docs = np.asarray(encode_documents(texts), dtype=np.float32)
    index_seconds = time.perf_counter() - started
    per_query: dict[str, dict[str, float]] = {}
    first: dict[str, int | None] = {}
    latencies: list[float] = []
    for query in queries:
        if not query.relevant_blocks:
            continue  # ranking metrics are undefined without relevant blocks
        t0 = time.perf_counter()
        vector = np.asarray(encode_query([query.text]), dtype=np.float32).reshape(-1)
        scores = docs @ vector
        order = np.argsort(-scores, kind="stable")[:100]
        latencies.append((time.perf_counter() - t0) * 1000)
        ranking = [keys[i] for i in order.tolist()]
        per_query[query.id] = query_metrics(ranking, query.relevant_blocks).as_dict()
        rank = next((i + 1 for i, k in enumerate(ranking) if k in query.relevant_blocks), None)
        first[query.id] = rank
    by_type_rows: dict[str, list[dict[str, float]]] = {}
    types = {q.id: q.type for q in queries}
    for qid, row in per_query.items():
        by_type_rows.setdefault(types[qid], []).append(row)
    return DenseRun(
        per_query=per_query,
        overall=mean_metrics(list(per_query.values())),
        by_type={t: mean_metrics(rows) for t, rows in sorted(by_type_rows.items())},
        latencies_ms=latencies,
        first_relevant_rank=first,
        index_seconds=index_seconds,
    )
