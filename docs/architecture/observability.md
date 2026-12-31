# Observability

Backend implementation: `apps/api/src/devasya_api/core/telemetry.py`, `core/logging.py`,
`middleware/request_id.py`, `workers/`. Frontend and collaboration sections are at the end.

## Principles

- Errors go to **Sentry**, traces go to **OpenTelemetry**. Sentry tracing is off
  (`traces_sample_rate=0`), so nothing is traced twice.
- With neither `SENTRY_DSN` nor `OTEL_EXPORTER_OTLP_ENDPOINT` set, the API and worker start
  normally, instrument nothing and export nothing.
- Telemetry never stops the service: initialisation failures are logged and ignored.
- No page titles, document content, tokens, passwords, request bodies, SQL parameters or
  database URLs leave the process.

## Initialisation

`init_telemetry(settings, service_name=None, app=None)` is called from `create_app` and from
the worker startup. It runs once per process (later calls only attach FastAPI
instrumentation to a new `app`). `instrument_engine(engine)` attaches SQLAlchemy tracing to
the API engine (in the app lifespan) and the worker engine (worker startup).

| Setting                                | Effect                                                                             |
| -------------------------------------- | ---------------------------------------------------------------------------------- |
| `SENTRY_DSN`                           | Enables Sentry. Unset: Sentry is not initialised                                   |
| `SENTRY_ENVIRONMENT`, `SENTRY_RELEASE` | Default to `APP_ENV` and `APP_VERSION`                                             |
| `OTEL_EXPORTER_OTLP_ENDPOINT`          | Enables tracing and the OTLP/HTTP exporter (`/v1/traces` is appended when missing) |
| `OTEL_SERVICE_NAME`                    | API service name. The worker reports `devasya-worker`                              |
| `OTEL_TRACES_SAMPLE_RATIO`             | Parent-based ratio sampler (default 1.0)                                           |

Resource attributes: `service.name`, `service.version` (`APP_VERSION`),
`deployment.environment.name` (`APP_ENV`).

## Tracing

One `TracerProvider` is registered once. Instrumented: FastAPI (server spans, excluding
`/health/live` and `/health/ready`), SQLAlchemy (API and worker engines), Redis (including
ARQ's connection). The relay creates an `outbox.relay.poll` span and injects the trace
context into the job; the job continues it in an `outbox.handle` span with `outbox.event_id`
and `outbox.outcome`.

Privacy: HTTP headers are not captured (so no `Authorization` or `Cookie` attributes), request
bodies are not captured, SQL spans hold the statement with bind placeholders only (no
parameter values), and no connection URL is attached. A FastAPI `server_request_hook`
rewrites `http.url`, `url.full`, `http.target` and `url.query` so that token-like query
parameters (any key containing `token`, `secret`, `password`, `api_key`, `session`, `jwt`, `signature`, ...) are replaced by `[Filtered]`.
Verified against a live OTLP receiver: a bearer token, a `?access_token=` value and the
database password never appeared in the exported bytes (`tests/unit/test_telemetry_spans.py`
covers the query case).

## Error reporting (Sentry 2.x)

Sentry stays on 2.x on purpose: 3.0 is new and widens default data collection.
`send_default_pii=False`, `include_local_variables=False`, `max_request_body_size="never"`.
Integrations: Starlette, FastAPI, ARQ (worker job errors).

`before_send` (`scrub_event`) and `before_breadcrumb` remove or mask:

- request bodies, cookies, and the `Authorization`, `Cookie`, `Set-Cookie`,
  `Proxy-Authorization` and `X-Api-Key` headers;
- any header, query parameter, extra or breadcrumb field whose key looks like a token,
  secret, password, API key, credential, session, JWT, DSN or signature;
- database and Redis URLs, bearer tokens and JWT-shaped strings in messages and exceptions;
- stack-frame variables, and every user field except an opaque `id`.

The unit tests exercise the scrubber function directly.

## Correlation

- `X-Request-ID` is accepted when safe, otherwise generated, echoed on the response, set as
  the `devasya.request_id` span attribute and as a Sentry tag.
- JSON logs carry `request_id` and, inside an active span, `trace_id` and `span_id`.
- Sentry events get `request_id` and `trace_id` tags. Worker jobs set the request id to
  `outbox-<event_id>`, so job logs and errors can be matched to an event.

## Worker health

Readiness: `python -m devasya_api.workers.readiness` (Postgres and Redis). The relay logs
`outbox relay poll failed; backing off` with the error class when Redis or Postgres is down.
Useful queries: unprocessed backlog (`processed_at IS NULL AND dead_lettered_at IS NULL`)
and dead letters (`dead_lettered_at IS NOT NULL`, with `last_error`).

## Frontend (apps/web)

`@sentry/nextjs` 11 through `instrumentation.ts` (server and edge configs),
`instrumentation-client.ts` and `withSentryConfig` (imported from `@sentry/nextjs/config`) in
`next.config.ts`. Options are built in `src/lib/observability/sentry-options.ts`:

- Enabled only when `NEXT_PUBLIC_SENTRY_DSN` is set; the build needs neither a DSN nor
  `SENTRY_AUTH_TOKEN` (source maps are uploaded only when `SENTRY_AUTH_TOKEN`,
  `SENTRY_ORG` and `SENTRY_PROJECT` are present at build time).
- `environment` and `release` from `NEXT_PUBLIC_SENTRY_ENVIRONMENT` /
  `NEXT_PUBLIC_SENTRY_RELEASE`.
- `tracesSampleRate` from `NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE`, default 0.1 in
  production and 0 elsewhere.
- `sendDefaultPii: false`. `beforeSend` and `beforeBreadcrumb`
  (`src/lib/observability/scrub.ts`) remove `Authorization` and cookie headers, JWT-like
  strings, and `code`/`token`-style query parameters from URLs (OAuth callback codes).
  Editor content is never attached: the editor holds content only in the Y.Doc and no
  breadcrumb or context reads it.

The browser has no OpenTelemetry SDK in M2; Sentry's browser tracing is the only
frontend tracer.

## Collaboration (apps/collab)

- JSON-lines logs (`src/logger.ts`) for the connection lifecycle: `connection opened`,
  `connection authenticated` (user id and role), `connection rejected` (reason category
  only), `connection closed`, plus load/store failures with the document name and error
  class. Tokens and document content are never logged.
- `@sentry/node` 11 is initialised only when `COLLAB_SENTRY_DSN` is set
  (`src/observability.ts`). Events carry the error class, the operation (`load`/`store`/
  `authenticate`) and the document name; request headers are removed. Without a DSN the
  reporter only logs.
- `/health` (liveness) and `/ready` (database pool check) return status only.
- Not done in M2: OpenTelemetry spans in the collab service, and testing Sentry delivery
  against a real DSN.

## Knowledge engine (M3)

Spans and logs carry identifiers, counts, timings and error classes only: projection
success/failure and block counts (collab), indexing latency, embedded/skipped counts and
queue age (worker), lexical/semantic/fused candidate counts, rerank and LLM latency, rejected
citations and empty retrievals (API). Question, evidence and answer text are never recorded
(asserted by `tests/integration/test_ask_telemetry.py`). Operational commands: `make
index-health`, `make dead-letters`.
