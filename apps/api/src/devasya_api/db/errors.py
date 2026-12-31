"""Translate database errors to the API error envelope. Never exposes SQL text."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.exc import DBAPIError

from devasya_api.core.errors import AppError, ConflictError, ForbiddenError

_CYCLE_CONSTRAINTS = frozenset({"ck_pages_no_cycle", "ck_pages_not_own_parent"})
_MEMBERSHIP_CONSTRAINTS = {
    "ck_memberships_last_owner": "last_owner",
    "ck_memberships_owner_protected": "owner_protected",
}

UNIQUE_VIOLATION = "23505"
FOREIGN_KEY_VIOLATION = "23503"
CHECK_VIOLATION = "23514"
INSUFFICIENT_PRIVILEGE = "42501"  # includes "violates row-level security policy"
INVALID_TEXT = "22P02"
STRING_TOO_LONG = "22001"


def _details(exc: DBAPIError) -> tuple[str | None, str | None]:
    orig = exc.orig
    cause = getattr(orig, "__cause__", None) or orig
    sqlstate = getattr(cause, "sqlstate", None) or getattr(orig, "sqlstate", None)
    constraint = getattr(cause, "constraint_name", None)
    return (
        sqlstate if isinstance(sqlstate, str) else None,
        constraint if isinstance(constraint, str) else None,
    )


def translate_db_error(exc: DBAPIError) -> AppError | None:
    """Map a known constraint/privilege failure to an AppError, or None if unknown."""
    sqlstate, constraint = _details(exc)
    if sqlstate == CHECK_VIOLATION and constraint in _CYCLE_CONSTRAINTS:
        return ConflictError(
            "A page cannot be moved into itself or one of its descendants.",
            code="page_hierarchy_cycle",
        )
    if sqlstate == CHECK_VIOLATION and constraint in _MEMBERSHIP_CONSTRAINTS:
        return ConflictError(
            "A workspace must keep its owner.", code=_MEMBERSHIP_CONSTRAINTS[constraint]
        )
    if sqlstate in (UNIQUE_VIOLATION, FOREIGN_KEY_VIOLATION):
        return ConflictError("The request conflicts with existing data.")
    if sqlstate == INSUFFICIENT_PRIVILEGE:
        return ForbiddenError()
    if sqlstate in (CHECK_VIOLATION, INVALID_TEXT, STRING_TOO_LONG):
        return AppError(
            "The request contains an invalid value.", code="validation_error", status_code=422
        )
    return None


@contextmanager
def mapped_db_errors() -> Iterator[None]:
    """Convert known DBAPIError cases to AppError; unknown ones propagate (generic 500)."""
    try:
        yield
    except DBAPIError as exc:
        mapped = translate_db_error(exc)
        if mapped is None:
            raise
        raise mapped from None
