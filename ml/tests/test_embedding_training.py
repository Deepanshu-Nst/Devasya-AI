import math

import pytest

from devasya_ml.evaluation.dataset import load_split
from devasya_ml.training.config import EmbeddingTrainConfig
from devasya_ml.training.data import _Tfidf, split_queries
from devasya_ml.training.dense import evaluate_dense
from devasya_ml.training.embedding_data import build_pairs, keyword_query, make_batches


@pytest.fixture(scope="module")
def train_pairs():  # type: ignore[no-untyped-def]
    train = load_split("train")
    fit, held = split_queries(list(train.queries), 5)
    pairs = build_pairs(
        train,
        fit,
        hard=1,
        heading_queries=True,
        keyword_queries=True,
        keyword_terms=4,
        exclude_texts=frozenset(q.text for q in held),
    )
    return train, fit, held, pairs


def test_pairs_come_from_train_only_and_negatives_are_not_relevant(train_pairs) -> None:  # type: ignore[no-untyped-def]
    train, fit, held, pairs = train_pairs
    evaluation = load_split("eval")
    eval_texts = {b.text for b in evaluation.blocks()} | {q.text for q in evaluation.queries}
    train_keys = set(train.block_index())
    held_texts = {q.text.lower() for q in held}
    relevant = {q.id: set(q.relevant_blocks) for q in fit}
    passages = {k: p.positive for p in pairs for k in [p.positive_key]}
    kinds = {p.kind for p in pairs}
    assert kinds == {"query", "heading", "keywords"}
    for pair in pairs:
        assert pair.positive_key in train_keys
        assert pair.query not in eval_texts and pair.query.lower() not in held_texts
        assert pair.positive not in eval_texts
        assert len(pair.negatives) == 1 and pair.negatives[0] != pair.positive
        if pair.kind == "query":
            relevant_passages = {passages.get(k) for k in relevant[pair.query_id]}
            assert pair.negatives[0] not in relevant_passages


def test_batches_have_no_in_batch_false_negatives(train_pairs) -> None:  # type: ignore[no-untyped-def]
    _, _, _, pairs = train_pairs
    batches = make_batches(pairs, 8, seed=1)
    assert batches == make_batches(pairs, 8, seed=1)
    seen: list[int] = []
    for batch in batches:
        assert 2 <= len(batch) <= 8
        assert len({pairs[i].page_key for i in batch}) == len(batch)
        assert len({pairs[i].query.lower() for i in batch}) == len(batch)
        seen += batch
    assert len(seen) == len(set(seen))
    assert len(seen) >= len(pairs) - 8


def test_keyword_query_drops_stop_words() -> None:
    index = _Tfidf({"a": "spare parts ship from the warehouse", "b": "the robot stops"})
    query = keyword_query("Spare parts are shipped from the Rotterdam warehouse", index, 3)
    assert "the" not in query.split() and "from" not in query.split()
    assert len(query.split()) == 3


def test_dense_evaluation_with_an_oracle_encoder() -> None:
    """An encoder that maps each relevant block to the query direction ranks it first."""
    train = load_split("train")
    queries = [q for q in train.queries if q.relevant_blocks][:5]
    blocks = train.blocks()
    keys = [b.key for b in blocks]

    def docs(texts):  # type: ignore[no-untyped-def]
        rows = []
        for key in keys:
            rows.append([1.0 if key in q.relevant_blocks else 0.0 for q in queries] + [0.1])
        return [[x / math.sqrt(sum(v * v for v in row)) for x in row] for row in rows]

    def query(texts):  # type: ignore[no-untyped-def]
        i = next(n for n, q in enumerate(queries) if q.text == texts[0])
        return [[1.0 if n == i else 0.0 for n in range(len(queries))] + [0.0]]

    run = evaluate_dense(train, queries, encode_documents=docs, encode_query=query)
    assert set(run.per_query) == {q.id for q in queries}
    assert run.overall["hit@1"] == 1.0
    assert run.overall["recall@10"] == 1.0
    assert len(run.latencies_ms) == 5


def test_embedding_config_file_is_valid() -> None:
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "training" / "embeddings.config.json"
    cfg = EmbeddingTrainConfig.model_validate_json(path.read_text())
    assert cfg.dimensions == 384
    assert cfg.base_revision == "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
