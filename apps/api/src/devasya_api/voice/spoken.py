"""Spoken-text conversion: strip citation markers, drop the confidence line, chunk sentences."""

from __future__ import annotations

import re

MARKER = re.compile(r"\s*\[S\d+\]")
_CONFIDENCE_LINE = re.compile(r"^\s*confidence\s*:", re.IGNORECASE)
_BOUNDARY = re.compile(r"(?<=[.!?])\s+|\n+")
_ABBREVIATIONS = ("e.g.", "i.e.", "etc.", "vs.", "dr.", "mr.", "ms.", "mrs.", "no.", "fig.")
MIN_SENTENCE_CHARS = 12
MAX_SENTENCE_CHARS = 280
_MARKER_PREFIX = re.compile(r"\[S?\d*$")


def clean_for_speech(text: str) -> str:
    """Remove ``[S#]`` markers, markdown emphasis and the ``Confidence:`` line."""
    lines = [line for line in text.splitlines() if not _CONFIDENCE_LINE.match(line)]
    out = MARKER.sub("", "\n".join(lines))
    out = re.sub(r"[*_`#>]+", "", out)
    return re.sub(r"[ \t]+", " ", out).strip()


def attribution(titles: list[str]) -> str:
    """One natural closing sentence naming the source page(s)."""
    unique = list(dict.fromkeys(t.strip() for t in titles if t.strip()))
    if not unique:
        return ""
    if len(unique) == 1:
        return f"That came from the page {unique[0]}."
    return f"That came from {unique[0]} and {len(unique) - 1} other page" + (
        "s." if len(unique) > 2 else "."
    )


class SentenceChunker:
    """Incrementally turns streamed text into speakable sentences.

    A marker split across deltas (``[S`` + ``1]``) is held back until it closes, so it is never
    spoken. Short fragments are merged into the next sentence.
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._carry = ""

    def feed(self, delta: str) -> list[str]:
        self._buffer += delta
        hold = _MARKER_PREFIX.search(self._buffer)
        stable = self._buffer[: hold.start()] if hold else self._buffer
        pending = self._buffer[len(stable) :]
        sentences, rest = self._split(stable)
        self._buffer = rest + pending
        return sentences

    def flush(self) -> list[str]:
        text, self._buffer = self._buffer, ""
        out, rest = self._split(text, final=True)
        kept = "" if _CONFIDENCE_LINE.match(rest) else rest
        tail = clean_for_speech(self._carry + " " + kept)
        self._carry = ""
        if tail:
            out.append(tail)
        return out

    def _split(self, text: str, *, final: bool = False) -> tuple[list[str], str]:
        parts = _BOUNDARY.split(text)
        if len(parts) == 1 and len(text) < MAX_SENTENCE_CHARS:
            return [], text
        sentences: list[str] = []
        complete, rest = parts[:-1], parts[-1]
        while len(rest) >= MAX_SENTENCE_CHARS:
            cut = rest.rfind(" ", 0, MAX_SENTENCE_CHARS)
            cut = cut if cut > 0 else MAX_SENTENCE_CHARS
            complete.append(rest[:cut])
            rest = rest[cut:].lstrip()
        for part in complete:
            if _CONFIDENCE_LINE.match(part):
                continue
            candidate = (self._carry + " " + part).strip() if self._carry else part
            if candidate.lower().endswith(_ABBREVIATIONS):
                self._carry = candidate
                continue
            cleaned = clean_for_speech(candidate)
            if not cleaned:
                self._carry = ""
                continue
            if len(cleaned) < MIN_SENTENCE_CHARS and not final:
                self._carry = candidate
                continue
            self._carry = ""
            sentences.append(cleaned)
        return sentences, rest


def speakable(text: str) -> list[str]:
    """All sentences of a complete text (used when nothing was streamed)."""
    chunker = SentenceChunker()
    return [*chunker.feed(text), *chunker.flush()]
