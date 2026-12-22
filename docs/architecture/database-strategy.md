# Database strategy

> **M2 update (2026-12-18):** revision `0002_workspace_core` implements the first seven
> tables plus `outbox_event_receipts`. Policies use only `app.user_id` through
> `app_security.member_role()` rather than the `app.workspace_id` shape sketched below, and
> M2 adds the `devasya_authz`, `devasya_worker` and `devasya_collab` roles. Current details:
> `rls-and-tenant-isolation.md` and `workspace-data-model.md`.

## Principles

1. **Alembic is the single source of truth for the schema.** Application code never
   calls `Base.metadata.create_all()`; schema changes ship only as reviewed Alembic
   revisions in `apps/api/migrations/versions/`.
2. **Two database roles.** Migrations and the running application use different
   credentials (table below).
3. **Tenant isolation in two layers.** The API checks authorisation, and PostgreSQL
   row-level security (RLS) enforces the same rule. A bug in one layer must not leak data.
4. **Native types where they matter:** `uuid` keys, `timestamptz`, `jsonb` for typed
   property bags, `vector` for embeddings, `tsvector` for full-text search, `bytea` for
   Yjs document state.

## Roles (M1)

Created for local development by `infra/docker/postgres/init/` and mirrored on Neon.

| Role               | Used by                            | Privileges                                                                                                                                                                                                                       |
| ------------------ | ---------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `devasya_migrator` | Alembic (`MIGRATION_DATABASE_URL`) | Owns the `devasya` database and the `public` schema; runs DDL. Not a superuser.                                                                                                                                                  |
| `devasya_app`      | API and workers (`DATABASE_URL`)   | `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`. `CONNECT` and schema `USAGE`; `SELECT/INSERT/UPDATE/DELETE` on tables and `USAGE/SELECT` on sequences through default privileges granted by `devasya_migrator`. No DDL. |

`CREATE` on schema `public` is revoked from `PUBLIC`. Because `devasya_app` does not own
the tables, RLS applies to it. Tables also use `FORCE ROW LEVEL SECURITY` so policies
apply even to the owner when it connects outside migrations.

## Migrations (M1)

- `apps/api/alembic.ini` and `apps/api/migrations/env.py` (async, asyncpg). The URL comes
  from `MIGRATION_DATABASE_URL` through the API's `Settings`, never from `alembic.ini`.
- `0001_extensions`: `vector`, `pg_trgm`, `citext`. No business tables in M1.
  `pg_trgm` and `citext` are trusted extensions that the migration role creates and owns.
  `vector` is not a trusted extension, so the platform provisions it (the compose init
  script locally, the Neon owner role in production). The revision's
  `CREATE EXTENSION IF NOT EXISTS vector` is then a no-op, and its downgrade leaves
  `vector` in place.
- CI runs `upgrade head → downgrade base → upgrade head` against a real
  pgvector container, so every revision must be reversible.
- Commands: `make migrate`, `make migrate-down`, `make migration m="..."`.

## Transaction-scoped request context (implemented helper, wired in M2)

Each request that touches tenant data opens a transaction and sets:

```sql
SELECT set_config('app.user_id', :user_id, true),
       set_config('app.workspace_id', :workspace_id, true);
```

The third argument `true` scopes the setting to the current transaction, so a pooled
connection cannot carry one user's context into another request. The helper is
`devasya_api.db.rls.set_request_context`. Values are bound parameters, never string
interpolation. RLS policies read them with `current_setting('app.user_id', true)::uuid`.

Policy shape for workspace-scoped tables:

```sql
ALTER TABLE pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE pages FORCE ROW LEVEL SECURITY;
CREATE POLICY pages_member_access ON pages
  USING (EXISTS (
    SELECT 1 FROM memberships m
    WHERE m.workspace_id = pages.workspace_id
      AND m.user_id = current_setting('app.user_id', true)::uuid))
  WITH CHECK (workspace_id = current_setting('app.workspace_id', true)::uuid);
```

If the setting is missing, `current_setting(..., true)` returns NULL and the policy
matches no rows, so the default is no access.

## Planned schema (M2 onward)

Every tenant table carries `workspace_id uuid NOT NULL` (except `users` and
`workspaces`), `created_at`/`updated_at timestamptz`, and a composite index that starts
with `workspace_id`.

| Table                       | Purpose                                                  | Notes                                                                                                                                     |
| --------------------------- | -------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `users`                     | Mirror of Supabase Auth users                            | `id` = Supabase `sub`; no passwords stored                                                                                                |
| `workspaces`                | Tenant root                                              |                                                                                                                                           |
| `memberships`               | user ↔ workspace with role (`owner`, `editor`, `viewer`) | unique (workspace_id, user_id); drives every RLS policy                                                                                   |
| `pages`                     | Page tree                                                | `parent_id` self-reference, `position` for ordering, soft delete                                                                          |
| `blocks`                    | Block projection of page content for search and AI       | derived from the Yjs document; the Yjs state is canonical                                                                                 |
| `page_documents`            | Yjs state per page                                       | `state bytea` holding `Y.encodeStateAsUpdate` output, never JSON                                                                          |
| `databases`                 | User-defined databases                                   | property schema in `jsonb`, validated by Pydantic                                                                                         |
| `database_rows`             | Rows                                                     | `properties jsonb` with GIN index                                                                                                         |
| `documents`                 | Uploaded files and web captures                          | `storage_path` into a private Supabase bucket, checksum, MIME type                                                                        |
| `document_chunks`           | Retrieval units                                          | `content`, `tsv tsvector` (generated), `embedding vector(n)` with HNSW index, `embedding_model` and version, source offsets for citations |
| `conversations`, `messages` | Ask threads                                              | messages store citations as `jsonb` references to chunk IDs                                                                               |
| `entities`                  | People, projects, organisations                          | `canonical_id` for entity-resolution merges                                                                                               |
| `decisions`                 | Decision log                                             | links to source chunk/block, decided_at, status                                                                                           |
| `tasks`                     | Tasks extracted or created                               | links to source and assignee                                                                                                              |
| `agent_runs`                | One row per agent execution                              | status, model, token/cost totals, trace ID                                                                                                |
| `changesets`                | Proposed AI modifications                                | status `proposed → approved/rejected → applied → reverted`; holds forward and inverse operations                                          |
| `outbox_events`             | Transactional outbox                                     | written in the same transaction as the domain change (see `event-pipeline.md`)                                                            |

Embedding dimension is fixed per `embedding_model` value. Changing models means a new
column or table plus a backfill job, not mixing dimensions in one column.

## Cross-workspace isolation tests (planned, M2)

Shipped with the first tenant table, run in `api-integration` CI:

1. Create workspaces A and B with distinct users, connected as `devasya_app`.
2. With context set to user A, `SELECT` on every tenant table returns no rows from B.
3. `INSERT`/`UPDATE` with B's `workspace_id` under A's context fails the `WITH CHECK`.
4. With no context set, every tenant table returns zero rows.
5. After a transaction commits, a new transaction on the same pooled connection has no
   context (proves `set_config(..., true)` scoping).
6. A meta-test lists all tables in `public` and fails if any tenant table lacks
   `relrowsecurity` and `relforcerowsecurity`.

## Storage

Files live in private Supabase Storage buckets under `workspace/<workspace_id>/...`.
The API checks membership and issues short-lived signed URLs; buckets are never public.
Postgres stores only metadata and the storage path.

## Neon specifics

- Use the pooled endpoint for `DATABASE_URL` and the direct endpoint for
  `MIGRATION_DATABASE_URL` (DDL and advisory locks need a direct session).
- Session-level `SET` is avoided because of transaction pooling; only transaction-scoped
  `set_config(..., true)` is used.

## M2.1 and M3 schema

Migrations 0003 (invitations, owner guards, access notifications), 0004 (block projection
columns, `pages.title_search`, `page_index_status`, `block_embeddings` with HNSW, conversations,
messages, citations) and 0005 (privilege hardening). Round-trip on a scratch database:
`make migrate-roundtrip`; fresh install: `make db-fresh-check`; grants: `make db-audit`.
