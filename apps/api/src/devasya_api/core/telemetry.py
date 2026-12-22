"""Error reporting (Sentry) and tracing (OpenTelemetry) setup.

* Sentry reports errors only. Its own tracing stays off so OpenTelemetry is the single
  tracer. Everything is scrubbed in ``before_send`` and nothing is sent without a DSN.
* OpenTelemetry tracing is active only when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set (or a
  span processor is injected, which tests do). One ``TracerProvider`` is created and
  registered once per process. Spans never carry SQL parameters or request bodies.
* :func:`init_telemetry` is idempotent: a second call does nothing.
"""

from __future__ import annotations

import logging
import re
import threading
import weakref
from collections.abc import Mapping, Sequence
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from sqlalchemy.ext.asyncio import AsyncEngine

from devasya_api.core.config import Settings
from devasya_api.core.request_context import get_request_id

logger = logging.getLogger("devasya_api.telemetry")

REDACTED = "[Filtered]"
_SENSITIVE_HEADERS = frozenset(
    {"authorization", "cookie", "set-cookie", "proxy-authorization", "x-api-key"}
)
_SENSITIVE_KEY = re.compile(
    r"(token|secret|password|passwd|pwd|api[-_]?key|apikey|authorization|credential|"
    r"cookie|session|jwt|dsn|signature)",
    re.IGNORECASE,
)
_DATABASE_URL = re.compile(
    r"\b(?:postgres(?:ql)?(?:\+\w+)?|redis|rediss|mysql|mongodb(?:\+srv)?)://[^\s'\"]+",
    re.IGNORECASE,
)
_BEARER = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")

_lock = threading.Lock()
_state: dict[str, Any] = {"initialised": False, "provider": None}


# --- Sentry scrubbing -------------------------------------------------------------------


def scrub_string(value: str) -> str:
    """Mask database URLs, bearer tokens and JWT-looking strings inside free text."""
    value = _DATABASE_URL.sub(REDACTED, value)
    value = _BEARER.sub(f"Bearer {REDACTED}", value)
    return _JWT.sub(REDACTED, value)


def _scrub_query_string(query: str) -> str:
    parts = []
    for pair in query.split("&"):
        key, sep, _ = pair.partition("=")
        parts.append(f"{key}={REDACTED}" if sep and _SENSITIVE_KEY.search(key) else pair)
    return "&".join(parts)


def _scrub_url(url: str) -> str:
    base, sep, query = url.partition("?")
    return f"{scrub_string(base)}{sep}{_scrub_query_string(query)}" if sep else scrub_string(base)


def _scrub_value(key: str | None, value: Any, depth: int = 0) -> Any:
    if key is not None and _SENSITIVE_KEY.search(key):
        return REDACTED
    if depth > 8:
        return REDACTED
    if isinstance(value, str):
        return scrub_string(value)
    if isinstance(value, Mapping):
        return {str(k): _scrub_value(str(k), v, depth + 1) for k, v in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, bytes | bytearray):
        return [_scrub_value(None, v, depth + 1) for v in value]
    return value


def _scrub_headers(headers: Any) -> Any:
    if isinstance(headers, Mapping):
        return {
            k: REDACTED
            if str(k).lower() in _SENSITIVE_HEADERS or _SENSITIVE_KEY.search(str(k))
            else _scrub_value(None, v)
            for k, v in headers.items()
        }
    if isinstance(headers, list):
        return [[h[0], REDACTED] if str(h[0]).lower() in _SENSITIVE_HEADERS else h for h in headers]
    return headers


def _scrub_request(request: dict[str, Any]) -> None:
    request.pop("data", None)  # request bodies are never sent
    request.pop("cookies", None)
    request.pop("env", None)
    if "headers" in request:
        request["headers"] = _scrub_headers(request["headers"])
    if isinstance(request.get("url"), str):
        request["url"] = _scrub_url(request["url"])
    if "query_string" in request:
        qs = request["query_string"]
        request["query_string"] = _scrub_query_string(qs) if isinstance(qs, str) else REDACTED


def scrub_event(event: dict[str, Any], hint: Any = None) -> dict[str, Any] | None:
    """Sentry ``before_send``: remove secrets and bodies, then add correlation ids."""
    request = event.get("request")
    if isinstance(request, dict):
        _scrub_request(request)
    for section in ("extra", "contexts", "user"):
        if isinstance(event.get(section), dict):
            event[section] = _scrub_value(None, event[section])
    user = event.get("user")
    if isinstance(user, dict):  # only an opaque id may stay
        event["user"] = {k: v for k, v in user.items() if k == "id"}
    if isinstance(event.get("message"), str):
        event["message"] = scrub_string(event["message"])
    logentry = event.get("logentry")
    if isinstance(logentry, dict):
        event["logentry"] = _scrub_value(None, logentry)
    for exc in (event.get("exception") or {}).get("values", []) or []:
        if isinstance(exc.get("value"), str):
            exc["value"] = scrub_string(exc["value"])
        for frame in (exc.get("stacktrace") or {}).get("frames", []) or []:
            frame.pop("vars", None)
    for crumb in (event.get("breadcrumbs") or {}).get("values", []) or []:
        scrub_breadcrumb(crumb)
    tags = event.setdefault("tags", {})
    if isinstance(tags, dict):
        request_id = get_request_id()
        if request_id and "request_id" not in tags:
            tags["request_id"] = request_id
        trace_id = current_trace_id()
        if trace_id and "trace_id" not in tags:
            tags["trace_id"] = trace_id
    return event


def scrub_breadcrumb(crumb: dict[str, Any], hint: Any = None) -> dict[str, Any] | None:
    """Sentry ``before_breadcrumb``."""
    if isinstance(crumb.get("message"), str):
        crumb["message"] = scrub_string(crumb["message"])
    if isinstance(crumb.get("data"), dict):
        data = _scrub_value(None, crumb["data"])
        if isinstance(data.get("url"), str):
            data["url"] = _scrub_url(data["url"])
        data.pop("http.query", None)
        crumb["data"] = data
    return crumb


# --- Correlation ------------------------------------------------------------------------


def current_trace_id() -> str | None:
    """Hex trace id of the active span, or ``None`` when there is none."""
    ctx = trace.get_current_span().get_span_context()
    return f"{ctx.trace_id:032x}" if ctx.is_valid else None


def current_span_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return f"{ctx.span_id:016x}" if ctx.is_valid else None


# --- Initialisation ---------------------------------------------------------------------


def _init_sentry(settings: Settings) -> bool:
    if settings.sentry_dsn is None:
        return False
    import sentry_sdk
    from sentry_sdk.integrations.arq import ArqIntegration
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration

    sentry_sdk.init(
        dsn=settings.sentry_dsn.get_secret_value(),
        environment=settings.sentry_environment or settings.app_env,
        release=settings.sentry_release or settings.app_version,
        send_default_pii=False,
        # No Sentry tracing or profiling: OpenTelemetry is the single tracer.
        traces_sample_rate=0.0,
        profiles_sample_rate=0.0,
        include_local_variables=False,
        max_request_body_size="never",
        before_send=scrub_event,  # type: ignore[arg-type]
        before_breadcrumb=scrub_breadcrumb,
        integrations=[
            StarletteIntegration(),
            FastApiIntegration(),
            ArqIntegration(),
        ],
    )
    return True


def _build_provider(
    settings: Settings, service_name: str, processors: Sequence[SpanProcessor]
) -> TracerProvider:
    resource = Resource.create(
        {
            "service.name": service_name,
            "service.version": settings.app_version,
            "deployment.environment.name": settings.app_env,
        }
    )
    provider = TracerProvider(
        resource=resource,
        sampler=ParentBased(TraceIdRatioBased(settings.otel_traces_sample_ratio)),
    )
    if settings.otel_exporter_otlp_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        endpoint = settings.otel_exporter_otlp_endpoint.rstrip("/")
        if not endpoint.endswith("/v1/traces"):
            endpoint = f"{endpoint}/v1/traces"
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    for processor in processors:
        provider.add_span_processor(processor)
    return provider


def _instrument_libraries(provider: TracerProvider) -> None:
    from opentelemetry.instrumentation.redis import RedisInstrumentor

    RedisInstrumentor().instrument(tracer_provider=provider)


def _uninstrument_libraries() -> None:
    from opentelemetry.instrumentation.redis import RedisInstrumentor

    RedisInstrumentor().uninstrument()


_instrumented_engines: weakref.WeakSet[Any] = weakref.WeakSet()


def instrument_engine(engine: AsyncEngine) -> None:
    """Trace queries on ``engine`` (API or worker). Spans carry the statement text with
    bind placeholders only; parameter values and connection URLs are never recorded.
    No-op when tracing is off, and safe to call twice for the same engine."""
    provider = _state["provider"]
    sync_engine = engine.sync_engine
    if provider is None or sync_engine in _instrumented_engines:
        return
    from opentelemetry.instrumentation.sqlalchemy.engine import EngineTracer
    from opentelemetry.metrics import get_meter
    from opentelemetry.semconv._incubating.metrics.db_metrics import (
        create_db_client_connection_count,
    )

    EngineTracer(  # type: ignore[no-untyped-call]
        provider.get_tracer("devasya_api.sqlalchemy"),
        sync_engine,
        create_db_client_connection_count(get_meter("devasya_api.sqlalchemy")),
        enable_commenter=False,
    )
    _instrumented_engines.add(sync_engine)


_URL_ATTRIBUTES = ("http.url", "url.full", "http.target")
_QUERY_ATTRIBUTES = ("url.query",)


def _scrub_server_span(span: Any, scope: dict[str, Any]) -> None:
    """Server request hook: mask token-like query parameters in URL span attributes.

    The ASGI instrumentation records the raw URL and query string on the server span
    before this hook runs; this overwrites them with scrubbed copies.
    """
    if span is None or not span.is_recording():
        return
    attributes = getattr(span, "attributes", None) or {}
    for key in _URL_ATTRIBUTES:
        value = attributes.get(key)
        if isinstance(value, str):
            span.set_attribute(key, _scrub_url(value))
    for key in _QUERY_ATTRIBUTES:
        value = attributes.get(key)
        if isinstance(value, str):
            span.set_attribute(key, _scrub_query_string(value))


def instrument_fastapi_app(app: Any) -> None:
    """Attach the FastAPI HTTP server instrumentation (no header or body capture)."""
    provider = _state["provider"]
    if provider is None or getattr(app.state, "_otel_instrumented", False):
        return
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls="/health/live,/health/ready",
        server_request_hook=_scrub_server_span,
    )
    app.state._otel_instrumented = True


def init_telemetry(
    settings: Settings,
    *,
    service_name: str | None = None,
    app: Any = None,
    span_processors: Sequence[SpanProcessor] = (),
) -> bool:
    """Initialise Sentry and OpenTelemetry once per process. Returns ``True`` on first run.

    Later calls only attach the FastAPI instrumentation to ``app`` when one is given.
    """
    with _lock:
        first = not _state["initialised"]
        if first:
            _state["initialised"] = True
            try:
                sentry_on = _init_sentry(settings)
            except Exception:
                logger.exception("sentry initialisation failed")
                sentry_on = False
            tracing_on = bool(settings.otel_exporter_otlp_endpoint or span_processors)
            if tracing_on:
                provider = _build_provider(
                    settings, service_name or settings.otel_service_name, span_processors
                )
                trace.set_tracer_provider(provider)
                _state["provider"] = provider
                _instrument_libraries(provider)
            logger.info(
                "telemetry initialised",
                extra={"sentry": sentry_on, "tracing": tracing_on},
            )
        if app is not None:
            instrument_fastapi_app(app)
        return first


def shutdown_telemetry() -> None:
    """Flush and stop exporters. Called on worker shutdown."""
    provider = _state["provider"]
    if provider is not None:
        provider.shutdown()
    try:
        import sentry_sdk

        sentry_sdk.flush(timeout=2)
    except Exception:
        logger.debug("sentry flush failed", exc_info=True)


def reset_telemetry_for_tests() -> None:
    """Undo :func:`init_telemetry` (tests only). Resets the OTel global provider guard."""
    with _lock:
        if _state["provider"] is not None:
            _uninstrument_libraries()
            _state["provider"].shutdown()
        _state.update(initialised=False, provider=None)
        trace._TRACER_PROVIDER = None
        trace._TRACER_PROVIDER_SET_ONCE._done = False
