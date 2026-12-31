"""Deterministic phrase matching (no LLM): spoken approval, cancel, and modification intent."""

from __future__ import annotations

import re
from typing import Literal

Decision = Literal["approve", "reject", "ambiguous"]

_NORMALIZE = re.compile(r"[^a-z' ]+")
_FILLER = {"please", "thanks", "thank", "you", "kindly", "um", "uh", "well", "so", "then"}
_STRONG_APPROVE = {
    "yes",
    "yeah",
    "yep",
    "yup",
    "sure",
    "ok",
    "okay",
    "approve",
    "approved",
    "confirm",
    "confirmed",
    "apply",
    "absolutely",
    "definitely",
    "correct",
}
_APPROVE_WORDS = _STRONG_APPROVE | {
    "go",
    "ahead",
    "do",
    "it",
    "that",
    "this",
    "change",
    "the",
    "changes",
    "is",
    "thats",
    "fine",
    "right",
    "sounds",
    "good",
    "looks",
    "great",
}
_NEGATIVE = {
    "no",
    "nope",
    "not",
    "dont",
    "don't",
    "never",
    "reject",
    "rejected",
    "cancel",
    "discard",
    "stop",
    "wait",
    "undo",
    "nah",
    "decline",
}
_CANCEL_PHRASES = {
    "cancel",
    "cancel it",
    "cancel that",
    "cancel the run",
    "cancel the task",
    "stop the run",
    "stop the task",
    "abort",
    "abort the run",
}


def _tokens(text: str) -> list[str]:
    return _NORMALIZE.sub(" ", text.lower().replace("'", "'")).split()


def match_decision(text: str) -> Decision:
    """Classify an utterance spoken in answer to "Shall I apply this change?".

    Approve needs a strong affirmative and nothing but approval vocabulary (so "yes but change
    the title" is ambiguous). Reject needs a negative word and a short utterance. Everything else,
    including mixed signals, is ambiguous and is re-asked.
    """
    tokens = [t for t in _tokens(text) if t not in _FILLER]
    if not tokens or len(tokens) > 6:
        return "ambiguous"
    negative = any(t in _NEGATIVE for t in tokens)
    strong = any(t in _STRONG_APPROVE for t in tokens)
    joined = " ".join(tokens)
    if negative and strong:
        return "ambiguous"
    if negative:
        return "reject" if len(tokens) <= 4 else "ambiguous"
    if all(t in _APPROVE_WORDS for t in tokens) and (strong or joined in ("go ahead", "do it")):
        return "approve"
    return "ambiguous"


def is_cancel_phrase(text: str) -> bool:
    tokens = [t for t in _tokens(text) if t not in _FILLER]
    return " ".join(tokens) in _CANCEL_PHRASES


_QUESTION_WORDS = (
    "how",
    "what",
    "whats",
    "why",
    "when",
    "where",
    "who",
    "which",
    "is",
    "are",
    "does",
    "do",
    "did",
    "can",
    "could",
    "would",
    "will",
    "tell",
    "explain",
    "summarize",
    "summarise",
    "find",
    "show",
    "list",
    "describe",
)
_MODIFY_VERBS = (
    "create",
    "add",
    "delete",
    "remove",
    "rename",
    "move",
    "archive",
    "edit",
    "update",
    "change",
    "write",
    "rewrite",
    "append",
    "insert",
    "restore",
    "replace",
    "fix",
    "make",
    "set",
    "draft",
    "merge",
    "split",
    "reorganize",
    "reorganise",
    "clean",
    "organize",
    "organise",
    "file",
)
_LEAD_IN = re.compile(
    r"^(?:(?:please|hey|ok|okay|now|and|then)\s+)*"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|i\s+(?:want|need)\s+you\s+to\s+"
    r"|i(?:'d| would)\s+like\s+you\s+to\s+|go\s+ahead\s+and\s+|please\s+)?"
)


def looks_like_modification(text: str) -> bool:
    """True when an ask-mode utterance reads as a request to change the workspace."""
    lowered = _NORMALIZE.sub(" ", text.lower()).strip()
    lowered = _LEAD_IN.sub("", lowered).strip()
    first = lowered.split(" ", 1)[0] if lowered else ""
    # "can you rename ..." is caught by the lead-in; "how do I rename ..." is a question.
    return first in _MODIFY_VERBS
