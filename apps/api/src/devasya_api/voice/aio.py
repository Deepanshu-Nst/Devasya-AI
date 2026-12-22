"""Small async helpers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any


@asynccontextmanager
async def closing[T](iterator: AsyncIterator[T]) -> AsyncIterator[AsyncIterator[T]]:
    """Like ``contextlib.aclosing`` for ``AsyncIterator`` values that are async generators."""
    try:
        yield iterator
    finally:
        closer: Any = getattr(iterator, "aclose", None)
        if closer is not None:
            await closer()
