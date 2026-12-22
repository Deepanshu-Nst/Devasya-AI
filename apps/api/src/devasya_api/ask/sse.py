"""Server-sent events encoding (contract section 7)."""

from __future__ import annotations

import json
from typing import Any

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}
HEARTBEAT = ": heartbeat\n\n"
HEARTBEAT_SECONDS = 15.0


def encode_event(event: str, data: dict[str, Any]) -> str:
    """One SSE frame. JSON never contains a raw newline, so ``data`` is always one line."""
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"event: {event}\ndata: {payload}\n\n"
