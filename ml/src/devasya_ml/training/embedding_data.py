"""Contrastive training pairs for the Bi-Encoder, built from the TRAIN split only.

Three sources, all deterministic for a seed:

* ``query``: a TRAIN query and each of its relevant blocks (grade >= 1).
* ``heading`` (synthetic): ``"<last heading> - <page title>"`` (just the title when it
  contains the heading) for every non-heading block under a heading.
* ``keywords`` (synthetic): the top TF-IDF terms of a block's own text, a short keyword
  query (doc2query-style without a generator model).

Hard negatives are the non-relevant blocks with the highest TF-IDF similarity to the query,
boosted when on the same page as a positive (same miner as the reranker,
``training/data.py``). Blocks of the same section as a synthetic positive are never used as
its negatives (they may answer the same query). The eval split is never read here.
"""

from __future__ import annotations

import random
import re
from collections import Counter
from dataclasses import dataclass

from devasya_ml.evaluation.dataset import EvalBlock, EvalDataset, EvalQuery
from devasya_ml.evaluation.validate import validate_dataset
from devasya_ml.training.data import _Tfidf, passage_text

_WORD = re.compile(r"[a-z][a-z0-9]+")
_STOP_WORDS = (
    "the a an and or of to in on for with by at from is are be was were it this that these "
    "those as into per after before within when where who what which while all any each "
    "every only not no can must should will may our we you they their its has have had "
    "than then also out about over under up down more most other such via"
)
_STOP = frozenset(_STOP_WORDS.split())


@dataclass(frozen=True, slots=True)
class Pair:
    query_id: str
    query: str
    positive_key: str
    positive: str
    negatives: tuple[str, ...]
    page_key: str
    kind: str  # "query" | "heading" | "keywords"


def _passages(dataset: EvalDataset) -> dict[str, str]:
    titles = dataset.page_titles()
    return {
        b.key: passage_text(titles[b.page_key], " / ".join(b.heading_path), b.text)
        for b in dataset.blocks()
    }


def keyword_query(text: str, index: _Tfidf, terms: int) -> str:
    """Top ``terms`` TF-IDF words of ``text`` (stop words removed), in first-seen order."""
    words = [w for w in _WORD.findall(text.lower()) if w not in _STOP]
    if not words:
        return ""
    counts = Counter(words)
    ranked = sorted(counts, key=lambda w: (-counts[w] * index.idf.get(w, 0.0), words.index(w)))
    chosen = set(ranked[:terms])
    ordered: list[str] = []
    for word in words:
        if word in chosen and word not in ordered:
            ordered.append(word)
    return " ".join(ordered)


def _section(block: EvalBlock) -> tuple[str, tuple[str, ...]]:
    return block.page_key, block.heading_path


def build_pairs(
    dataset: EvalDataset,
    queries: list[EvalQuery],
    *,
    hard: int,
    heading_queries: bool,
    keyword_queries: bool,
    keyword_terms: int,
    exclude_texts: frozenset[str] = frozenset(),
) -> list[Pair]:
    """All training pairs. ``exclude_texts`` (e.g. held-out query texts) are never used."""
    problems = validate_dataset(dataset)
    if problems:
        raise ValueError("training data is invalid: " + "; ".join(problems[:5]))
    blocks = dataset.block_index()
    passages = _passages(dataset)
    index = _Tfidf(passages)
    titles = dataset.page_titles()
    keys = sorted(blocks)

    def negatives(query: str, excluded: set[str], pages: set[str]) -> tuple[str, ...]:
        if hard == 0:
            return ()
        ranked = sorted(
            (k for k in keys if k not in excluded),
            key=lambda k: (
                -(index.score(query, k) * (1.5 if blocks[k].page_key in pages else 1.0)),
                k,
            ),
        )
        return tuple(passages[k] for k in ranked[:hard])

    pairs: list[Pair] = []
    for query in queries:
        relevant = set(query.relevant_blocks)
        for key in sorted(relevant):
            pairs.append(
                Pair(
                    query.id,
                    query.text,
                    key,
                    passages[key],
                    negatives(query.text, relevant, set(query.relevant_pages)),
                    blocks[key].page_key,
                    "query",
                )
            )
    seen = {q.text.lower() for q in queries} | {t.lower() for t in exclude_texts}
    for key in keys:
        block = blocks[key]
        if block.block_type == "heading":
            continue
        section = _section(block)
        same_section = {k for k in keys if _section(blocks[k]) == section}
        synthetic: list[tuple[str, str]] = []
        if heading_queries and block.heading_path:
            heading, title = block.heading_path[-1], titles[block.page_key]
            text = title if heading.lower() in title.lower() else f"{heading} - {title}"
            synthetic.append(("heading", text))
        if keyword_queries:
            synthetic.append(("keywords", keyword_query(block.text, index, keyword_terms)))
        for kind, text in synthetic:
            if len(text) < 3 or (kind == "keywords" and text.lower() in seen):
                continue
            seen.add(text.lower())
            pairs.append(
                Pair(
                    f"syn-{kind}-{key}",
                    text,
                    key,
                    passages[key],
                    negatives(text, same_section, {block.page_key}),
                    block.page_key,
                    kind,
                )
            )
    return pairs


def make_batches(pairs: list[Pair], batch_size: int, seed: int) -> list[list[int]]:
    """Shuffled batches without in-batch false negatives.

    No batch holds two pairs with the same query text, the same positive block or positives
    on the same page (blocks of one page often answer each other's queries). Batches with
    fewer than two pairs are dropped (no in-batch negative).
    """
    order = list(range(len(pairs)))
    random.Random(seed).shuffle(order)  # noqa: S311 - reproducible, not security related
    batches: list[list[int]] = []
    pending = order
    while pending:
        batch: list[int] = []
        queries: set[str] = set()
        pages: set[str] = set()
        rest: list[int] = []
        for i in pending:
            pair = pairs[i]
            if (
                len(batch) < batch_size
                and pair.query.lower() not in queries
                and pair.page_key not in pages
            ):
                batch.append(i)
                queries.add(pair.query.lower())
                pages.add(pair.page_key)
            else:
                rest.append(i)
        if len(batch) < 2:
            break
        batches.append(batch)
        pending = rest
    return batches
