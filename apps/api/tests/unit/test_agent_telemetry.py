"""Event payload and span attribute sanitising."""

# ruff: noqa: PT018
from __future__ import annotations

from opentelemetry.sdk.trace import TracerProvider

from devasya_api.agents import telemetry
from devasya_api.core.telemetry import REDACTED


def test_payload_truncates_scrubs_and_bounds() -> None:
    out = telemetry.sanitize_payload(
        {
            "message": "x" * 1000,
            "url": "postgresql://user:pw@host/db failed",
            "api_key": "sk-123",
            "tokens": 12,
            "nested": {"a": {"b": {"c": {"d": {"e": 1}}}}},
            "items": list(range(500)),
        }
    )
    assert len(out["message"]) == 300
    assert "pw@host" not in out["url"]
    assert out["api_key"] == REDACTED
    assert out["tokens"] == 12  # numbers are not secrets
    assert out["nested"]["a"]["b"]["c"]["d"] == REDACTED  # depth bound
    assert len(out["items"]) == 50


def test_span_attributes_scrub_strings_and_drop_secret_keys() -> None:
    provider = TracerProvider()
    tracer = provider.get_tracer("t")
    with tracer.start_as_current_span("s") as span:
        telemetry.set_attrs(
            span,
            ok=True,
            count=3,
            error_code=None,
            api_key="sk-secret",
            note="Bearer abcdef.ghi redis://:pw@h:6379/0",
        )
        attrs = dict(span.attributes or {})  # type: ignore[attr-defined]
    assert attrs["ok"] is True and attrs["count"] == 3
    assert "api_key" not in attrs and "error_code" not in attrs
    assert "abcdef" not in str(attrs["note"]) and "pw@h" not in str(attrs["note"])
