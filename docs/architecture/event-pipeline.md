# Event pipeline and background processing

Status: the M2 implementation is described in `event-processing.md` (outbox relay, ARQ
worker, idempotency receipts, retries and dead letters). This file keeps the longer-term
design (embedding, organising and extraction jobs are M3+). There is no in-memory queue,
now or as a fallback.

## Flow

```
request handler / collab store hook
   │  one transaction
   ├─ domain write (pages, blocks, changesets ...)
   └─ INSERT outbox_events (id, workspace_id, type, payload jsonb, created_at,
                            available_at, attempts, processed_at)
          │
   outbox relay (ARQ cron job, every 1–2 s)
   │  SELECT ... FOR UPDATE SKIP LOCKED LIMIT n
   │  enqueue ARQ job with job_id = outbox event id (dedupe)
   │  mark processed_at
          ▼
   Redis (ARQ queues: default, embeddings, ai)
          ▼
   ARQ workers: embed chunks · auto-file captures · extract entities/decisions ·
                update living pages (as changesets) · daily brief · eval runs
```

## Why an outbox

Writing the event in the same transaction as the domain change means an event exists
if and only if the change committed. Enqueuing straight from a handler can lose events
(crash after commit) or emit events for rolled-back changes.

## Job rules

- **Idempotent:** jobs are keyed by `(event_id, job_type)`. Re-running a job yields the
  same result, for example by upserting embeddings keyed by
  `(chunk_id, embedding_model)`.
- **Retries:** exponential backoff with a maximum attempt count. After the final
  attempt, the job is recorded as failed with its error and surfaced in an operator view.
  Failures are never dropped silently.
- **Tenant context:** every job payload carries `workspace_id` and the acting user or
  system principal. The worker sets the same transaction-scoped RLS context as the API.
- **AI output:** jobs that change user-visible content (auto-filing, living pages)
  create changesets for approval. They do not write pages directly.
- **Debounce:** block edits arrive often; embedding jobs are coalesced per page with a
  short delay so a typing burst produces one job.

## Deployment

Workers run the API image with the ARQ entrypoint as a separate Fly.io process group,
so they scale independently of HTTP traffic. They import the same domain services as
the API.

## M3 events

`page.projection.updated` (written by collab in the store transaction) and
`page.index.requested` (reindex command, worker role) drive the indexing handler, which also
re-indexes on `page.updated` title changes. Status lives in `page_index_status`; see
[embedding-and-indexing.md](embedding-and-indexing.md).
