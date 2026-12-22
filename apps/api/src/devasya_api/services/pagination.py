"""Opaque keyset cursors: base64url(JSON [sort_key, id])."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime
from uuid import UUID

from devasya_api.core.errors import AppError


def _invalid() -> AppError:
    return AppError("Invalid cursor.", code="validation_error", status_code=422)


def encode_cursor(key: int | datetime, row_id: UUID) -> str:
    value: int | str = key.isoformat() if isinstance(key, datetime) else key
    raw = json.dumps([value, str(row_id)], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _decode(cursor: str) -> tuple[object, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
        if not (isinstance(data, list) and len(data) == 2 and isinstance(data[1], str)):
            raise _invalid()
        return data[0], UUID(data[1])
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise _invalid() from exc


def decode_int_cursor(cursor: str) -> tuple[int, UUID]:
    key, row_id = _decode(cursor)
    if not isinstance(key, int) or isinstance(key, bool):
        raise _invalid()
    return key, row_id


def decode_time_cursor(cursor: str) -> tuple[datetime, UUID]:
    key, row_id = _decode(cursor)
    if not isinstance(key, str):
        raise _invalid()
    try:
        parsed = datetime.fromisoformat(key)
    except ValueError as exc:
        raise _invalid() from exc
    if parsed.tzinfo is None:
        raise _invalid()
    return parsed, row_id
