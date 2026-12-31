"""Conversation history for follow-up questions.

* History is the last completed turns of **this** conversation (the caller's own, under RLS),
  sent as plain ``user`` / ``assistant`` chat messages between the system message and the
  final user message. It never enters the system message and never mixes with evidence.
* Assistant text is stripped of ``[S#]`` markers: those labels refer to an earlier evidence
  set and would collide with the labels of the current one.
* Budget: the newest pairs win; the oldest are dropped until the pairs fit the token budget,
  and a single over-long answer is cut at a sentence or word boundary.

Retrieval query rule (deterministic): a question is *context dependent* when it has at most
``SHORT_QUESTION_WORDS`` words, starts with a continuation phrase ("and", "what about", ...)
or contains a pronoun that points back ("it", "they", "this", ...). For such a question the
retrieval query is ``"<previous user question> <current question>"``, with the previous
question shortened first so that the current one is always kept whole.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from devasya_api.ask.citations import strip_citations
from devasya_api.ask.context import CHARS_PER_TOKEN, estimate_tokens, truncate_at_boundary
from devasya_api.llm.protocols import ChatMessage

SHORT_QUESTION_WORDS = 5
MAX_RETRIEVAL_QUERY_CHARS = 500
_ANAPHORA = frozenset(
    {"it", "its", "they", "them", "their", "this", "these", "those", "he", "she", "his",
     "her", "him", "there"}
)  # fmt: skip
_CONTINUATIONS = ("and ", "what about", "how about", "also ", "why ", "so ", "then ")
_WORD = re.compile(r"[a-z0-9']+")


@dataclass(frozen=True, slots=True)
class Turn:
    question: str
    answer: str


def is_context_dependent(question: str) -> bool:
    lowered = question.strip().lower()
    words = _WORD.findall(lowered)
    if len(words) <= SHORT_QUESTION_WORDS:
        return True
    if lowered.startswith(_CONTINUATIONS):
        return True
    return any(word in _ANAPHORA for word in words)


def retrieval_query(question: str, previous_question: str | None = None) -> str:
    """Query text for retrieval (at most 500 characters, whitespace-normalised)."""
    current = " ".join(question.split())[:MAX_RETRIEVAL_QUERY_CHARS]
    if not previous_question or not is_context_dependent(current):
        return current
    room = MAX_RETRIEVAL_QUERY_CHARS - len(current) - 1
    if room < 20:
        return current
    previous = truncate_at_boundary(" ".join(previous_question.split()), room).rstrip("…")
    return f"{previous} {current}"


def select_turns(turns: Sequence[Turn], *, max_turns: int, token_budget: int) -> list[Turn]:
    """The newest ``max_turns`` turns that fit ``token_budget`` (oldest dropped first)."""
    chosen: list[Turn] = []
    remaining = token_budget
    for turn in reversed(turns[-max_turns:] if max_turns > 0 else []):
        answer = " ".join(strip_citations(turn.answer).split())
        question = " ".join(turn.question.split())
        cost = estimate_tokens(question) + estimate_tokens(answer)
        if cost > remaining:
            room = remaining - estimate_tokens(question)
            if room < 20:
                break
            answer = truncate_at_boundary(answer, room * CHARS_PER_TOKEN)
            cost = estimate_tokens(question) + estimate_tokens(answer)
        chosen.append(Turn(question, answer))
        remaining -= cost
        if remaining <= 0:
            break
    chosen.reverse()
    return chosen


def history_messages(turns: Sequence[Turn]) -> list[ChatMessage]:
    messages: list[ChatMessage] = []
    for turn in turns:
        messages.append(ChatMessage(role="user", content=turn.question))
        messages.append(ChatMessage(role="assistant", content=turn.answer))
    return messages
