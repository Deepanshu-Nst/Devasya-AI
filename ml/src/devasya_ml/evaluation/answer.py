"""Answer-level metrics for the Ask evaluation (pure Python).

Inputs are plain data so any answer pipeline can be scored: the cited block keys, the
expected source keys of the query, and the answer split into sentences with their citations.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\[])")
_CITATION = re.compile(r"\[(\d+)\]")


@dataclass(frozen=True, slots=True)
class CitationScore:
    precision: float
    recall: float
    f1: float


def citation_scores(cited: Iterable[str], expected: Iterable[str]) -> CitationScore:
    """Precision/recall of cited block keys against the expected citation keys.

    No citations and no expectation (a correct abstention) scores 1.0 on both. Citations
    when nothing is expected score precision 0.0 (they cannot be right).
    """
    cited_set, expected_set = set(cited), set(expected)
    if not cited_set and not expected_set:
        return CitationScore(1.0, 1.0, 1.0)
    hits = len(cited_set & expected_set)
    precision = hits / len(cited_set) if cited_set else 0.0
    recall = hits / len(expected_set) if expected_set else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return CitationScore(precision, recall, f1)


def abstention_correct(abstained: bool, answerable: bool) -> bool:
    """An answerable query must be answered; an unanswerable one must be refused."""
    return abstained != answerable


@dataclass(frozen=True, slots=True)
class AbstentionStats:
    accuracy: float
    false_abstention_rate: float  # answerable queries that were refused
    false_answer_rate: float  # unanswerable queries that were answered


def abstention_stats(outcomes: Sequence[tuple[bool, bool]]) -> AbstentionStats:
    """``outcomes`` are ``(abstained, answerable)`` pairs."""
    if not outcomes:
        raise ValueError("no outcomes")
    answerable = [abstained for abstained, ok in outcomes if ok]
    unanswerable = [abstained for abstained, ok in outcomes if not ok]
    return AbstentionStats(
        accuracy=sum(abstention_correct(a, ok) for a, ok in outcomes) / len(outcomes),
        false_abstention_rate=sum(answerable) / len(answerable) if answerable else 0.0,
        false_answer_rate=(
            sum(not a for a in unanswerable) / len(unanswerable) if unanswerable else 0.0
        ),
    )


@dataclass(frozen=True, slots=True)
class AnswerSentence:
    text: str
    citations: tuple[str, ...]  # block keys resolved from the markers of this sentence


def split_sentences(answer: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_END.split(answer.strip()) if part.strip()]


def parse_cited_sentences(answer: str, sources: Sequence[str]) -> list[AnswerSentence]:
    """Split ``answer`` and resolve ``[n]`` markers (1-based) through ``sources``.

    Markers that point outside ``sources`` are dropped, so such a sentence counts as
    unsupported.
    """
    sentences: list[AnswerSentence] = []
    for part in split_sentences(answer):
        keys = tuple(
            sources[int(n) - 1] for n in _CITATION.findall(part) if 1 <= int(n) <= len(sources)
        )
        sentences.append(AnswerSentence(_CITATION.sub("", part).strip(), keys))
    return sentences


def unsupported_claim_rate(
    sentences: Sequence[AnswerSentence], valid_keys: Collection[str]
) -> float:
    """Share of sentences without at least one citation of a retrieved (valid) block."""
    if not sentences:
        return 0.0
    valid = set(valid_keys)
    return sum(not any(c in valid for c in s.citations) for s in sentences) / len(sentences)


def evidence_coverage(retrieved: Iterable[str], required: Iterable[str]) -> float:
    """Share of the required evidence blocks present in the context given to the model."""
    required_set = set(required)
    if not required_set:
        return 1.0
    return len(required_set & set(retrieved)) / len(required_set)
