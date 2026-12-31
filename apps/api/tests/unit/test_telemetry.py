"""Telemetry: Sentry scrubber, idempotent initialisation, default-off behaviour."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from devasya_api.core import telemetry
from devasya_api.core.config import Settings
from devasya_api.core.logging import JsonFormatter, RequestIdFilter
from devasya_api.core.request_context import reset_request_id, set_request_id
from devasya_api.core.telemetry import REDACTED, scrub_breadcrumb, scrub_event


@pytest.fixture(autouse=True)
def _clean_telemetry() -> Iterator[None]:
    telemetry.reset_telemetry_for_tests()
    yield
    telemetry.reset_telemetry_for_tests()


def _settings(**overrides: Any) -> Settings:
    return Settings(sentry_dsn=None, otel_exporter_otlp_endpoint=None, **overrides)


def test_disabled_by_default_starts_cleanly_and_exports_nothing() -> None:
    assert telemetry.init_telemetry(_settings()) is True
    assert telemetry._state["provider"] is None
    assert isinstance(trace.get_tracer_provider(), trace.ProxyTracerProvider)


def test_init_is_idempotent_and_does_not_double_instrument() -> None:
    exporter = InMemorySpanExporter()
    settings = _settings()
    assert telemetry.init_telemetry(settings, span_processors=[SimpleSpanProcessor(exporter)])
    provider = trace.get_tracer_provider()
    assert telemetry.init_telemetry(settings, span_processors=[SimpleSpanProcessor(exporter)]) is (
        False
    )
    assert trace.get_tracer_provider() is provider

    from opentelemetry.instrumentation.redis import RedisInstrumentor

    assert RedisInstrumentor().is_instrumented_by_opentelemetry


def test_resource_describes_the_service() -> None:
    telemetry.init_telemetry(
        _settings(app_env="test"),
        service_name="devasya-worker",
        span_processors=[SimpleSpanProcessor(InMemorySpanExporter())],
    )
    provider: Any = trace.get_tracer_provider()
    attrs = provider.resource.attributes
    assert attrs["service.name"] == "devasya-worker"
    assert attrs["deployment.environment.name"] == "test"
    assert "service.version" in attrs


def test_scrubber_removes_secrets_and_bodies() -> None:
    event: dict[str, Any] = {
        "request": {
            "url": "https://api.example.test/v1/x?access_token=abc123&page=2",
            "query_string": "token=abc&limit=5",
            "headers": {
                "Authorization": "Bearer abc.def.ghi",
                "Cookie": "sb=1",
                "Set-Cookie": "sb=2",
                "X-Request-ID": "r1",
            },
            "cookies": {"sb": "1"},
            "data": {"password": "hunter2", "title": "private page title"},
        },
        "extra": {"password": "hunter2", "db": "postgresql+asyncpg://u:pw@h:5433/d", "n": 1},
        "user": {"id": "u1", "email": "a@b.test", "ip_address": "1.2.3.4"},
        "message": "failed with postgresql://user:secret@db/x and Bearer abc.def",
        "exception": {
            "values": [
                {
                    "value": "cannot connect redis://:pw@cache:6379/0",
                    "stacktrace": {"frames": [{"vars": {"token": "t"}, "function": "f"}]},
                }
            ]
        },
        "breadcrumbs": {"values": [{"message": "GET /x?token=zzz", "data": {"api_key": "k"}}]},
    }
    out = scrub_event(event)
    assert out is not None
    blob = repr(out)
    for secret in (
        "abc.def.ghi",
        "hunter2",
        "pw@",
        "secret@",
        "abc123",
        "private page",
        "a@b.test",
    ):
        assert secret not in blob, secret
    request = out["request"]
    assert "data" not in request
    assert "cookies" not in request
    assert request["headers"]["Authorization"] == REDACTED
    assert request["headers"]["Cookie"] == REDACTED
    assert request["headers"]["Set-Cookie"] == REDACTED
    assert request["headers"]["X-Request-ID"] == "r1"
    assert request["url"].endswith("?access_token=[Filtered]&page=2")
    assert request["query_string"] == "token=[Filtered]&limit=5"
    assert out["extra"]["n"] == 1
    assert out["user"] == {"id": "u1"}
    assert out["breadcrumbs"]["values"][0]["data"]["api_key"] == REDACTED
    assert "vars" not in out["exception"]["values"][0]["stacktrace"]["frames"][0]


def test_scrubber_adds_request_and_trace_correlation() -> None:
    telemetry.init_telemetry(
        _settings(), span_processors=[SimpleSpanProcessor(InMemorySpanExporter())]
    )
    token = set_request_id("req-123")
    try:
        with trace.get_tracer("t").start_as_current_span("s"):
            out = scrub_event({})
            expected = telemetry.current_trace_id()
    finally:
        reset_request_id(token)
    assert out is not None
    assert out["tags"]["request_id"] == "req-123"
    assert out["tags"]["trace_id"] == expected
    assert len(expected or "") == 32


def test_breadcrumb_scrubber_masks_url_credentials() -> None:
    crumb = scrub_breadcrumb({"message": "x", "data": {"url": "http://h/p?token=a&b=1"}})
    assert crumb is not None
    assert crumb["data"]["url"] == "http://h/p?token=[Filtered]&b=1"


def test_json_logs_carry_request_and_trace_ids() -> None:
    telemetry.init_telemetry(
        _settings(), span_processors=[SimpleSpanProcessor(InMemorySpanExporter())]
    )
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "hello", None, None)
    token = set_request_id("req-9")
    try:
        with trace.get_tracer("t").start_as_current_span("s"):
            RequestIdFilter().filter(record)
            line = JsonFormatter().format(record)
    finally:
        reset_request_id(token)
    import json

    data = json.loads(line)
    assert data["request_id"] == "req-9"
    assert len(data["trace_id"]) == 32
    assert len(data["span_id"]) == 16


def test_sentry_configuration_is_privacy_preserving() -> None:
    import sentry_sdk
    from pydantic import SecretStr

    sent: list[Any] = []

    class _Capture(sentry_sdk.transport.Transport):
        def capture_envelope(self, envelope: Any) -> None:
            sent.append(envelope)

    settings = Settings(
        sentry_dsn=SecretStr("https://public@o0.ingest.invalid/1"),
        sentry_release="1.2.3",
        otel_exporter_otlp_endpoint=None,
        app_env="test",
    )
    try:
        assert telemetry.init_telemetry(settings)
        options = sentry_sdk.get_client().options
        assert options["send_default_pii"] is False
        assert options["traces_sample_rate"] == 0.0
        assert options["max_request_body_size"] == "never"
        assert options["environment"] == "test"
        assert options["release"] == "1.2.3"
        assert options["before_send"] is scrub_event
    finally:
        sentry_sdk.get_client().close(timeout=0)
        sentry_sdk.init()  # replace with a disabled client
