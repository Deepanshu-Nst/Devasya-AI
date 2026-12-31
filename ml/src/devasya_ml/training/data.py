"""Training examples (query, passage, label) with mined hard negatives.

Hard negatives are non-relevant blocks that look relevant: highest TF-IDF cosine similarity
to the query, with a preference for blocks of the same pages as the positives. Random
negatives are added for calibration. Everything is deterministic for a seed.
"""

from __future__ import annotations

import math
import random
import re
from collections import Counter
from dataclasses import dataclass

from devasya_ml.evaluation.dataset import EvalDataset, EvalQuery
from devasya_ml.evaluation.validate import validate_dataset

_WORD = re.compile(r"[a-z0-9]+")


def passage_text(title: str, heading_context: str, text: str) -> str:
    """Same layout the API gives the Cross-Encoder: title, headings, block text."""
    return "\n".join(part for part in (title, heading_context, text) if part)[:2000]


@dataclass(frozen=True, slots=True)
class Example:
    query_id: str
    query: str
    passage: str
    label: float
    kind: str  # "positive" | "hard_negative" | "random_negative"


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class _Tfidf:
    def __init__(self, documents: dict[str, str]) -> None:
        self.docs = {k: Counter(_tokens(v)) for k, v in documents.items()}
        df: Counter[str] = Counter()
        for counts in self.docs.values():
            df.update(counts.keys())
        n = len(self.docs)
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in df.items()}

    def score(self, query: str, key: str) -> float:
        counts = self.docs[key]
        total = sum(counts.values()) or 1
        return sum(
            self.idf.get(t, 0.0) * counts[t] / total for t in set(_tokens(query)) if t in counts
        )


def build_examples(
    dataset: EvalDataset,
    queries: list[EvalQuery],
    *,
    hard: int,
    random_count: int,
    seed: int,
) -> list[Example]:
    problems = validate_dataset(dataset)
    if problems:
        raise ValueError("training data is invalid: " + "; ".join(problems[:5]))
    titles = dataset.page_titles()
    blocks = dataset.block_index()
    passages = {
        key: passage_text(titles[b.page_key], " / ".join(b.heading_path), b.text)
        for key, b in blocks.items()
    }
    index = _Tfidf(passages)
    rng = random.Random(seed)  # noqa: S311 - reproducible sampling, not security related
    examples: list[Example] = []
    for query in queries:
        if not query.relevant_blocks:
            continue  # unanswerable queries have no positive to learn from
        positives = sorted(query.relevant_blocks)
        positive_pages = set(query.relevant_pages)
        candidates = [k for k in sorted(blocks) if k not in query.relevant_blocks]
        ranked = sorted(
            candidates,
            key=lambda k: (
                -(
                    index.score(query.text, k)
                    * (1.5 if blocks[k].page_key in positive_pages else 1.0)
                ),
                k,
            ),
        )
        for key in positives:
            examples.append(Example(query.id, query.text, passages[key], 1.0, "positive"))
        want = hard * len(positives)
        chosen = ranked[:want]
        examples += [
            Example(query.id, query.text, passages[k], 0.0, "hard_negative") for k in chosen
        ]
        pool = [k for k in candidates if k not in chosen]
        picks = rng.sample(pool, min(len(pool), random_count * len(positives)))
        examples += [
            Example(query.id, query.text, passages[k], 0.0, "random_negative") for k in picks
        ]
    return examples


def split_queries(
    queries: list[EvalQuery], every_nth: int
) -> tuple[list[EvalQuery], list[EvalQuery]]:
    """Deterministic train / validation split of the TRAIN queries (every n-th is held out)."""
    answerable = [q for q in queries if q.relevant_blocks]
    held = [q for i, q in enumerate(answerable) if (i + 1) % every_nth == 0]
    held_ids = {q.id for q in held}
    return [q for q in answerable if q.id not in held_ids], held
