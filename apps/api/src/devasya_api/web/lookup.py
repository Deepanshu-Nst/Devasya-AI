"""Whether a question is a factual lookup the web can answer (used for automatic search).

Deterministic and conservative: only questions asking what/who/when/where something is, or
about news, prices, dates and "latest" facts. Creative, coding, advice and small-talk
questions never trigger a search on their own.
"""

from __future__ import annotations

import re

_LOOKUP = re.compile(
    r"^\s*(?:(?:hey|hi|ok|so|please)[,!]?\s+)*(?:"
    r"what\s+(?:is|are|was|were|'s)\b|who\s+(?:is|are|was|were|'s)\b|"
    r"when\s+(?:is|are|was|were|does|did)\b|where\s+(?:is|are|was|were)\b|"
    r"(?:do|did)\s+you\s+know\s+(?:about|of|who|what)\b|tell\s+me\s+about\b|"
    r"have\s+you\s+heard\s+(?:of|about)\b|is\s+there\s+(?:a|an|any)\b)",
    re.IGNORECASE,
)
_TIMELY = re.compile(
    r"\b(?:latest|news|today|this\s+week|this\s+year|current(?:ly)?|price|score|"
    r"schedule|release\s+date|20[2-9]\d)\b",
    re.IGNORECASE,
)
_GENERIC = re.compile(
    r"^\s*(?:what\s+is|what\s+are|who\s+is)\s+(?:a|an|the)?\s*"
    r"(?:difference|meaning|definition|purpose)\b",
    re.IGNORECASE,
)


def is_lookup_question(question: str) -> bool:
    text = " ".join(question.split())
    if not text or len(text) > 300 or _GENERIC.match(text):
        return False
    return bool(_LOOKUP.match(text) or _TIMELY.search(text))


_STOP = frozenset(
    [
        "what",
        "who",
        "when",
        "where",
        "is",
        "are",
        "was",
        "were",
        "the",
        "a",
        "an",
        "of",
        "at",
        "in",
        "on",
        "for",
        "to",
        "about",
        "do",
        "did",
        "you",
        "know",
        "tell",
        "me",
        "have",
        "heard",
        "there",
        "any",
        "this",
        "that",
        "and",
        "or",
        "university",
        "college",
    ]
)


def subject_terms(question: str) -> set[str]:
    """Content words of a lookup question ("Damru Fest at Rishihood" -> damru, fest, ...)."""
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]{2,}", question.lower())
    return {w for w in words if w not in _STOP}


def evidence_covers(question: str, texts: list[str]) -> bool:
    """True when one evidence text mentions (nearly) all of the question's content words."""
    terms = subject_terms(question)
    if not terms:
        return True
    # Short subjects must match fully ("Damru Fest" is not "Quantica fest"); longer
    # questions may miss one word.
    need = len(terms) if len(terms) <= 3 else len(terms) - 1
    for text in texts:
        lowered = text.lower()
        if sum(1 for t in terms if t in lowered) >= need:
            return True
    return False
