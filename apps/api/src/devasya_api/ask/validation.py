"""Question validation (422 ``validation_error``)."""

from __future__ import annotations

import unicodedata

from devasya_api.core.errors import AppError

_ALLOWED_CONTROL = frozenset("\n\r\t")


def validate_question(question: str, max_chars: int) -> str:
    """Return the trimmed question or raise 422 for blank, too long or control characters."""
    text = question.strip()
    if not text:
        raise AppError("question must not be blank", code="validation_error", status_code=422)
    if len(text) > max_chars:
        raise AppError(
            f"question must be at most {max_chars} characters",
            code="validation_error",
            status_code=422,
        )
    if any(unicodedata.category(c) == "Cc" and c not in _ALLOWED_CONTROL for c in text):
        raise AppError(
            "question contains control characters", code="validation_error", status_code=422
        )
    return text
