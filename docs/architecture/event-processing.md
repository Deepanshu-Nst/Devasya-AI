# Event processing (transactional outbox, M2)

Implementation: `apps/api/src/devasya_api/workers/`. Event types and payloads are fixed by
[m2-integration-contract.md](m2-integration-contract.md) section 4. This document describes
everything that happens after the row is committed. Embeddings, classification, extraction
and agents are not implemented (Milestone 3).

## Pipeline

```
API mutation txn ──commit──▶ outbox_events row
                                   │  relay poll (devasya_worker role)
                                   ▼
        claim: SELECT … FOR UPDATE SKIP LOCKED, set claimed_at, attempts + 1
                                   │  enqueue_job(job_id = "outbox:<event_id>")
                                   ▼
                          Redis (ARQ queue)
                                   │
                                   ▼
   job: lock row → validate → handler → receipt + processed_at   (one transaction)
```

- **Producer.** The API writes the event in the same transaction as the mutation
  (`devasya_app` has INSERT only). A rolled-back mutation therefore produces no event.
- **Relay.** A background task inside the worker process polls every
  `OUTBOX_POLL_INTERVAL_SECONDS`. One statement picks up to `OUTBOX_BATCH_SIZE` due,
  unfinished rows with `FOR UPDATE SKIP LOCKED` and stamps `claimed_at`, so parallel relays
  never claim the same row. A row is claimable when `available_at <= now()` and it is
  unclaimed or its claim is older than `OUTBOX_CLAIM_TIMEOUT_SECONDS` (the lease).
- **Job.** `process_outbox_event(event_id)` runs under ARQ. Results are not kept
  (`keep_result = 0`), so the same job id can be enqueued again for a retry.
- **Worker role.** `WORKER_DATABASE_URL` (`devasya_worker`) may SELECT `outbox_events`,
  UPDATE only `attempts, available_at, claimed_at, processed_at, dead_lettered_at,
last_error`, and SELECT/INSERT `outbox_event_receipts`. It cannot read pages, documents
  or users, and the code never needs to: payloads carry identifiers only.

## Delivery guarantee: at-least-once

An event can be delivered more than once (a worker dies after the handler ran but before
Redis forgets the job, a lease expires while a slow job is still running, Redis is flushed).
Exactly-once is not claimed. Handlers must be idempotent.

Idempotency is enforced in the database, not by ARQ:

1. The job locks the event row (`SELECT … FOR UPDATE`). Two concurrent deliveries serialise.
2. If the event is already processed or dead-lettered, the job only acknowledges.
3. If a receipt `(event_id, handler)` exists but `processed_at` is unset, the job sets
   `processed_at` without running the handler.
4. Otherwise the handler runs, the receipt is inserted and `processed_at` is set, all in the
   **same transaction** as the handler's own database writes. A crash or cancellation rolls
   everything back and the event is reclaimed after the lease.

The deterministic ARQ job id (`outbox:<event_id>`) only suppresses duplicate enqueues while a
job is queued or running. It is an optimisation.

Handler names for receipts are `core.<event_type>` (for example `core.page.created`).
Handlers that perform non-database side effects (M3) must make those effects idempotent
themselves, keyed by the event id.

## Handlers and validation

Built-in handlers exist for `workspace.created`, `page.created`, `page.updated`,
`page.moved` and `page.archived`. Each validates the payload with a strict Pydantic model
(`v` must be `1`, ids must be UUID strings, no extra keys, no type coercion) and checks
that payload ids match the event row (`page_id` equals `aggregate_id`; `workspace_id` equals
the row's workspace). The built-in handler writes one structured log line with identifiers
only.

Unknown event types, invalid payloads, inconsistent ids and missing handlers are permanent
failures: the event gets `last_error` and `dead_lettered_at` immediately and is never marked
processed.

## Retries, dead letters, stale claims

| Situation                         | Outcome                                                                                                                                                    |
| --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Handler raises                    | `last_error` set, claim cleared, `available_at = now() + delay`                                                                                            |
| `attempts >= OUTBOX_MAX_ATTEMPTS` | `dead_lettered_at` set. Poison events are found with `WHERE dead_lettered_at IS NOT NULL`                                                                  |
| Permanent failure                 | Dead-lettered on the first attempt                                                                                                                         |
| Worker crashes mid-job            | Claim goes stale after the lease and is reclaimed. `attempts` counts every claim, so an event that keeps killing workers is dead-lettered by the relay too |

`attempts` increases when an event is claimed. Backoff is
`min(OUTBOX_RETRY_MAX_SECONDS, OUTBOX_RETRY_BASE_SECONDS * 2^(attempts-1))` multiplied by a
random factor in [0.5, 1.0] (jitter). Defaults: 5 s base, 900 s cap, 8 attempts.

`last_error` holds `ExceptionClass: short message` only: at most 300 characters of message,
at most 1000 in total, URL credentials masked, no payload values. For validation failures it
lists field names and error types, never the offending values.

## Redis or database outage

- **Redis unavailable.** If `enqueue_job` fails, the relay releases the claims it just took
  (restoring `attempts`), logs `outbox relay poll failed; backing off` with the error class,
  and retries with exponential backoff up to 30 s. Nothing is marked processed.
- **Database unavailable.** The poll fails the same way and backs off. A job that cannot
  record its outcome fails and leaves the claim in place; the lease reclaims it.
- **Readiness.** `python -m devasya_api.workers.readiness` exits 0 only when Postgres
  (as `devasya_worker`) and Redis answer. In-process, `check_readiness` also reports `relay`
  while the last poll failed. ARQ additionally writes a health-check key every 30 s
  (`arq --check devasya_api.workers.settings.WorkerSettings`).

## Shutdown

On SIGINT/SIGTERM ARQ stops taking jobs and gives running jobs `job_completion_wait`
(20 s) to finish. Jobs still running are cancelled; their transaction rolls back, the event
stays claimed and is reclaimed after the lease. The relay stops, the engine is disposed and exporters flush.

## Running

```
cd apps/api && uv run arq devasya_api.workers.settings.WorkerSettings   # make dev-worker
```

Settings: `WORKER_DATABASE_URL`, `REDIS_URL`, `ARQ_QUEUE_NAME`, `OUTBOX_POLL_INTERVAL_SECONDS`,
`OUTBOX_BATCH_SIZE`, `OUTBOX_MAX_ATTEMPTS`, `OUTBOX_CLAIM_TIMEOUT_SECONDS`,
`OUTBOX_RETRY_BASE_SECONDS`, `OUTBOX_RETRY_MAX_SECONDS`. Run more than one worker for
throughput or availability; claims do not overlap. The lease must exceed the longest job
(`job_timeout` is 120 s).

`OutboxRelay(scope=[workspace_id, …])` restricts claims to given workspaces. Tests use it so
parallel suites on a shared database never claim each other's events.

## Known limits

- The trace of the request that wrote the event is not stored on the row (no column), so the
  job span continues the relay poll's trace, not the original request's.
- Events of deleted workspaces are removed by the foreign key cascade, even if unprocessed.
- Ordering is by `available_at, created_at` per poll but not guaranteed across workers.
