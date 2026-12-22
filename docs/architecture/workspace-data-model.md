# Workspace data model (M2)

Source of truth: `apps/api/migrations/versions/0002_workspace_core.py`. ORM models in
`apps/api/src/devasya_api/db/models/` map it for queries only (`create_all` is never called).
Writes use Core `insert()`/`update()` with explicit columns because `devasya_app` has
column-level privileges.

## Tables

| Table                                    | Key columns and rules                                                                                                                                       |
| ---------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `users`                                  | `id` = Supabase `sub`; `email` (citext), `display_name`, `avatar_url` (https only) are display data copied from verified claims at bootstrap                |
| `workspaces`                             | `owner_user_id`, `slug` unique, `is_personal`; partial unique index `uq_workspaces_personal_owner` allows one personal workspace per user                   |
| `memberships`                            | PK `(workspace_id, user_id)`, `role` in owner/editor/viewer                                                                                                 |
| `pages`                                  | adjacency list: `parent_page_id` with composite FK `(workspace_id, parent_page_id)` to `(workspace_id, id)`; `position` bigint; `archived_at`; `created_by` |
| `page_documents`                         | one row per page (`uq_page_documents_page_id`); `yjs_state` bytea (collab only), `version`                                                                  |
| `blocks`                                 | projection of the document: `(workspace_id, page_id)` FK, optional parent block in the same page                                                            |
| `outbox_events`, `outbox_event_receipts` | transactional outbox and worker idempotency markers                                                                                                         |

## Hierarchy and cycles

A parent must be in the same workspace (composite FK), and `ck_pages_not_own_parent` blocks
`parent = self`. The trigger `trg_pages_guard_hierarchy` walks the ancestors of the new parent and
raises `check_violation` (`ck_pages_no_cycle`) if the page appears. The API maps both to 409
`page_hierarchy_cycle`. Creating or moving under an archived or foreign parent returns 404.

## Tree serialisation

All tree changes (create, move, archive) take
`pg_advisory_xact_lock(hashtextextended('devasya.pages.tree:' || workspace_id, 0))`, the same key
the trigger uses. Two concurrent moves therefore cannot each pass the cycle check and together form
a cycle, and sibling renumbering is atomic. Bootstrap uses a separate per-user lock
(`devasya.bootstrap:<user_id>`) with the unique index as backstop.

## Positions

Siblings are ordered by `(position, id)` among non-archived pages. New positions use steps of 1024.
Placing between two neighbours takes the integer midpoint. When no gap remains (difference < 2)
all siblings are renumbered to multiples of 1024 in one transaction and the new page takes its slot
(`services/positions.py`). "Append" is the last position plus 1024; placing first uses first minus 1024.
`after_page_id`/`before_page_id` must be non-archived siblings under the target parent, otherwise 422.

## Archive

`DELETE` sets `archived_at = now()` on the page and all non-archived descendants in one transaction
(recursive CTE, depth limit 1000). Nothing is physically deleted (no `DELETE` privilege). Tree
queries filter `archived_at IS NULL`; `GET`, `PATCH`, `DELETE` of an archived page return 404.
`page.archived` carries up to 100 ids in `archived_page_ids`; larger subtrees add
`"truncated": true` and `"archived_count"` to stay under the 8 KiB payload constraint.

## Pagination

Cursors are opaque base64url JSON: `[position, id]` for the page tree, `[created_at, id]` for
workspaces. Invalid cursors return 422 `validation_error`.

## Outbox events

`services.events.record_event(session, workspace_id=, actor_user_id=, aggregate_type=, aggregate_id=,
event_type=, payload=)` inserts into `outbox_events` in the caller's transaction and adds `"v": 1`.
Payloads hold identifiers only. Events written: `workspace.created`, `page.created`, `page.updated`
(changed fields only; a no-op patch writes nothing), `page.moved`, `page.archived`. A failing event
write rolls back the page and its document row (tested).

## Documents and blocks

- Yjs is canonical: the collab service stores `page_documents.yjs_state` and bumps `version`. The
  API creates the empty `page_documents` row with the page and never reads or writes Yjs bytes.
- `document_name` = `workspace/{workspace_id}/page/{page_id}`; `can_edit` is true for owner/editor.
- `blocks` is a rebuildable projection, not dual-written by the API. Plan: a worker triggered by
  document-change events decodes `yjs_state`, derives blocks (id, type, parent, position,
  properties), and replaces the page's rows in one transaction, stamping `source_revision` with the
  document `version`. Rows older than the current version are stale. Search, backlinks and
  embeddings (later milestones) read blocks; if they are lost they are rebuilt from Yjs.

## Membership management (M2.1)

Implemented in `services/members.py`; routes in `api/v1/members.py`.

- Only owners change or remove members (`Permission.MANAGE_MEMBERS`, checked in the service
  layer first; RLS policies `memberships_owner_update/delete` are the backstop). Non-members get
  404, other roles 403.
- Owners move members between `editor` and `viewer` only. The PATCH body type excludes `owner`
  (422), so there is no self-promotion path; the update policy's `WITH CHECK` rejects `owner`
  independently. A target that is an owner (including the caller) returns 409 `owner_protected`.
  The DB triggers `ck_memberships_owner_protected` and `ck_memberships_last_owner` are the
  backstop and map to the same 409 codes (`owner_protected`, `last_owner`) in `db/errors.py`.
- Removal deletes the `memberships` row. The `AFTER DELETE` trigger issues
  `NOTIFY devasya_access` (membership/delete) so collab drops live connections; REST access ends
  at once because every request re-checks membership. A role change notifies only when the role
  actually changed.
- Listing joins `users` (co-member visibility, `users_comember_select`). `email` is returned only
  when the caller is an owner. Order: owner, editor, viewer, then `joined_at`, `user_id`. The
  keyset cursor reuses `services/pagination` by folding (role rank, `joined_at` in epoch
  microseconds) into one integer (`rank << 52 | micros`).

## Invitation security (M2.1)

Implemented in `services/invitations.py` and `auth/email_verification.py`.

- Token: `secrets.token_urlsafe(32)`. Only `sha256(token)` (32 bytes) is stored in
  `workspace_invitations.token_hash`, which `devasya_app` can insert but never select (42501).
  The token appears once, in the `invite_url` fragment (`{WEB_APP_URL}/invite#token=...`) of the
  201 response (`Cache-Control: no-store`). Tokens, hashes, URLs and e-mail addresses are not
  logged.
- E-mail is stripped and lower-cased and must look like `local@domain` (3 to 320 characters);
  the table has the same CHECK constraint.
- At most one open invitation exists per (workspace, e-mail) (partial unique index). Creating a
  new one first sets `revoked_at` on the previous open invitation in the same transaction.
  Expiry is `now() + INVITATION_TTL_HOURS` on the database clock.
- List returns open invitations (pending and expired, status computed against `now()`), newest
  first. Revoke sets `revoked_at` and is idempotent; accepted invitations are left unchanged.
- Preview and accept call `app_security.preview_invitation` / `accept_invitation` in the request
  transaction. Accept first obtains the verified e-mail from Supabase Auth
  (`GET /auth/v1/user` with the caller's own token and the publishable key; requires 200,
  `id == sub`, non-null `email_confirmed_at`, non-empty `email`), then runs `ensure_user`
  (the `memberships.user_id` foreign key), then the function. Missing Supabase URL or publishable
  key, timeouts and non-200/401 answers produce 503 `auth_unavailable`; a 401 from Supabase is
  a 401. The e-mail never comes from JWT claims or the request body.
- The function locks the invitation row (`FOR UPDATE`), so concurrent accepts serialise: one
  membership is created, the same user's replay returns 200, another user gets 404.
