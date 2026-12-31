"""Automatic conversation titles: the deterministic heuristic and the title cleaner.

A conversation starts with :func:`heuristic_title` of its first message. After the first
completed answer an LLM may replace it with a short summary (``devasya_api.ask.titles``),
but only while the title is still automatic (:func:`is_automatic_title`): a title the user
chose is never overwritten. Pure functions, no I/O.
"""

from __future__ import annotations

import re

from devasya_api.domain.ask import MAX_TITLE_CHARS

MAX_AUTO_TITLE_CHARS = 60
MAX_AUTO_TITLE_WORDS = 6
FALLBACK_TITLE = "New conversation"
GREETING_TITLE = "Quick hello"
THANKS_TITLE = "Thanks"

_GREETINGS = frozenset(
    {
        "hi",
        "hii",
        "hello",
        "hey",
        "heya",
        "hiya",
        "yo",
        "howdy",
        "greetings",
        "namaste",
        "good morning",
        "good afternoon",
        "good evening",
        "hi there",
        "hello there",
        "hey there",
        "how are you",
        "how are you doing",
        "hows it going",
        "whats up",
        "sup",
    }
)
_THANKS = frozenset(
    {"thanks", "thank you", "thx", "ty", "thanks a lot", "thank you so much", "many thanks"}
)
# Words a truncated title should not end on ("What is the deadline for the" -> "... deadline").
_TRAILING_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "of",
        "for",
        "to",
        "in",
        "on",
        "at",
        "by",
        "with",
        "and",
        "or",
        "but",
        "from",
        "about",
        "into",
        "is",
        "are",
        "was",
        "were",
        "be",
        "my",
        "your",
        "our",
        "their",
        "this",
        "that",
        "its",
        "as",
    }
)
_TRAILING_PUNCTUATION = " \t.,;:!?-\u2013\u2014\u2026"
_WRAPPING = " \t\"'`*#_>\u201c\u201d\u2018\u2019\u00ab\u00bb"
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_NON_WORD = re.compile(r"[^\w\s]")
_TITLE_PREFIX = re.compile(r"^\s*(?:conversation\s+)?title\s*[:\-]\s*", re.IGNORECASE)


MAX_GENERATED_WORDS = 10
# Conversational openers that say nothing about the topic ("Do you know about X" -> "X").
_LEADING_FILLER = re.compile(
    r"^(?:(?:hey|hi|hello|ok|okay|so|please)[,!]?\s+)*"
    r"(?:do you know (?:about|of|what)|can you (?:tell me|explain|help me with)(?: about)?|"
    r"could you (?:tell me|explain)(?: about)?|tell me (?:about|more about)|"
    r"i want to know (?:about)?|explain|what do you know about|have you heard (?:of|about)|"
    r"give me (?:info|information) (?:on|about))\s+",
    re.IGNORECASE,
)


def title_from_question(question: str) -> str:
    """The raw first-message title (the behaviour before automatic titles)."""
    return " ".join(question.split())[:MAX_TITLE_CHARS]


def _normalized(text: str) -> str:
    return " ".join(_NON_WORD.sub("", text.lower()).split())


def _capitalize(text: str) -> str:
    return text[:1].upper() + text[1:] if text[:1].islower() else text


def _bounded(words: list[str]) -> str:
    """At most ``MAX_AUTO_TITLE_WORDS`` words / ``MAX_AUTO_TITLE_CHARS`` chars, tidy ending."""
    words = words[:MAX_AUTO_TITLE_WORDS]
    while len(words) > 1 and words[-1].strip(_TRAILING_PUNCTUATION).lower() in _TRAILING_STOPWORDS:
        words.pop()
    title = " ".join(words)
    if len(title) > MAX_AUTO_TITLE_CHARS:
        cut = title[: MAX_AUTO_TITLE_CHARS + 1].rsplit(" ", 1)[0]
        title = cut if cut and len(cut) <= MAX_AUTO_TITLE_CHARS else title[:MAX_AUTO_TITLE_CHARS]
    return title.rstrip(_TRAILING_PUNCTUATION)


def heuristic_title(text: str) -> str:
    """Deterministic title from a first message: greetings get a fixed title, anything else
    its first sentence, cut to six words, without a dangling stopword or end punctuation."""
    normalized = _normalized(text)
    if normalized in _GREETINGS:
        return GREETING_TITLE
    if normalized in _THANKS:
        return THANKS_TITLE
    line = next((ln for ln in text.splitlines() if ln.strip(_WRAPPING)), "")
    sentence = next((s for s in _SENTENCE_END.split(line.strip()) if s.strip(_WRAPPING)), "")
    plain = sentence.strip(_WRAPPING)
    topic = _LEADING_FILLER.sub("", plain).strip(_WRAPPING)
    words = (topic or plain).split()
    if topic and topic != plain:
        words = words[:4]  # only the topic is left: keep it short
    title = _capitalize(_bounded(words)) if words else ""
    return title if any(ch.isalnum() for ch in title) else FALLBACK_TITLE


def clean_title(raw: str) -> str | None:
    """Normalise a model-written title; ``None`` when nothing usable is left."""
    line = next((ln for ln in raw.splitlines() if ln.strip(_WRAPPING)), "")
    line = _TITLE_PREFIX.sub("", line.strip(_WRAPPING)).strip(_WRAPPING)
    # A reply that is a sentence or an answer, not a title, is discarded rather than cut
    # into a misleading fragment ("The workspace does not con…"); the heuristic title stays.
    if len(line.split()) > MAX_GENERATED_WORDS:
        return None
    title = _capitalize(_bounded(line.split()).strip(_WRAPPING))
    title = title.rstrip(_TRAILING_PUNCTUATION)
    return title if any(ch.isalnum() for ch in title) else None


def is_automatic_title(current: str, first_message: str | None) -> bool:
    """True while ``current`` is still a title the server derived from the first message."""
    if not current:
        return True
    if first_message is None:
        return False
    return current in (heuristic_title(first_message), title_from_question(first_message))
