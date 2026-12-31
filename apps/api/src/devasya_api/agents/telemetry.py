"""Agent spans and event payload sanitising.

Spans: ``agent.run``, ``agent.node.<name>``, ``agent.tool``, ``agent.approval.wait``.
Attributes are ids, counts, durations and error codes only. Prompts, tool arguments, tool
outputs, document text and credentials never reach a span, a log line or an event: strings
are truncated and passed through the same scrubber Sentry uses.
"""

from __future__ import annotations

from typing import Any

from opentelemetry import trace

from devasya_api.core.telemetry import _SENSITIVE_KEY, REDACTED, scrub_string

# Tests replace this with a private provider's tracer (see tests/unit/test_agent_telemetry.py).
tracer = trace.get_tracer("devasya_api.agents")

_MAX_STRING = 300
_MAX_ITEMS = 50
_MAX_DEPTH = 4


def set_attrs(span: trace.Span, **attrs: Any) -> None:
    """Set scalar attributes; secret-looking keys are dropped, strings truncated."""
    for key, value in attrs.items():
        if value is None:
            continue
        if isinstance(value, bool | int | float):  # numbers cannot carry a secret
            span.set_attribute(key, value)
        elif not _SENSITIVE_KEY.search(key):
            span.set_attribute(key, scrub_string(str(value))[:128])


def sanitize_payload(value: Any, depth: int = 0, *, max_string: int = _MAX_STRING) -> Any:
    """Event payload: JSON scalars, short scrubbed strings, bounded lists and dicts."""
    if depth > _MAX_DEPTH:
        return REDACTED
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return scrub_string(value)[:max_string]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in list(value.items())[:_MAX_ITEMS]:
            secret_key = isinstance(v, str) and _SENSITIVE_KEY.search(str(k))
            out[str(k)[:64]] = (
                REDACTED if secret_key else sanitize_payload(v, depth + 1, max_string=max_string)
            )
        return out
    if isinstance(value, list | tuple):
        return [
            sanitize_payload(v, depth + 1, max_string=max_string) for v in list(value)[:_MAX_ITEMS]
        ]
    return str(value)[:_MAX_STRING]
