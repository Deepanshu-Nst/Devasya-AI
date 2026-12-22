# ADR 0004: Workspace sharing and live access revocation

Status: accepted (M2.1)

## Context

M2 had owner/editor/viewer memberships but no way to manage them, and collaboration
connections were authorised once, at connect time. A user whose token expired, whose role
changed, or who was removed kept a working socket until it dropped. Sharing must work
without a Supabase service-role key, and access changes must take effect on live sockets.

## Decision

1. **Workspace membership stays the only access boundary.** No page-level ACLs (the product
   spec does not ask for them). Owners manage members; they can assign editor or viewer
   only. Owner transfer is out of scope. The database enforces this too: the update/insert
   policies allow only `editor`/`viewer` for owner-driven changes, and a trigger keeps at
   least one owner per workspace (plus the M2 guard on the creator's owner membership).
2. **Invitation links with hashed one-time tokens.** `secrets.token_urlsafe(32)` (256 bits)
   is returned once in the link `…/invite#token=…` (fragment, so it never reaches server
   logs). Only `sha256(token)` is stored; the API role cannot even select the hash.
   Acceptance runs in `app_security.accept_invitation`, a SECURITY DEFINER function owned by
   the NOLOGIN role `devasya_invites`, which locks the invitation row, checks expiry,
   revocation and the e-mail, inserts the membership for `app_security.current_user_id()`
   only, and marks the invitation accepted, all in one statement's transaction. Re-inviting
   an address revokes its previous open link. No e-mail is sent (no provider configured).
3. **Verified e-mail from Supabase Auth, not from JWT profile claims or the request.**
   The API calls `GET /auth/v1/user` with the caller's own access token and the public
   publishable key and requires a non-null `email_confirmed_at` and `id == sub`. JWT
   `user_metadata` is user-editable and is never used for authorisation.
4. **Transactional notifications over PostgreSQL LISTEN/NOTIFY.** Row triggers on
   `memberships` (role change, delete) and `pages` (archive) call
   `pg_notify('devasya_access', …)` with identifiers only. NOTIFY is delivered only after
   commit, so a rolled-back change never revokes anyone and a committed change always
   notifies listeners that are connected. No new service and no Redis channel are needed.
5. **Collab enforces authorisation for the life of the connection.** A registry tracks
   live connections by user, workspace and page. A lease closes each connection at the
   token's `exp`; `beforeHandleMessage` rejects messages after expiry as a second guard. A
   dedicated listener connection closes affected sockets on notifications. Because
   notifications sent while the listener is disconnected are lost, every reconnect of the
   listener triggers a full re-check of all live connections, and a periodic batched
   re-check (default 30 s) is the fallback. If the database cannot be reached, connections
   whose last successful check is older than the staleness limit (default 60 s) are closed.
   Clients reconnect and go through full authentication again (viewer → read-only).

## Alternatives considered

- **Supabase admin invites (service-role key).** Rejected: the key bypasses RLS and must
  never reach these services.
- **Trusting the JWT `email` claim.** Rejected: whether it is confirmed depends on project
  settings, and `user_metadata` is writable by the user.
- **Polling only.** Rejected: revocation would lag by the polling interval. Polling remains
  as the fallback.
- **Redis pub/sub published by the API after commit.** Rejected: publish-after-commit can be
  lost on a crash between commit and publish; NOTIFY is part of the transaction.
- **Closing only the Hocuspocus document connection.** Not enough in Hocuspocus 4.11
  (`Connection.close()` detaches the document but keeps the socket), so the WebSocket is
  closed with 4401 to force a fresh authentication.

## Consequences

- Revocation latency is the NOTIFY delivery time (milliseconds) while the listener is up,
  and at most the re-check interval otherwise.
- Closing the socket also drops other documents multiplexed on it; the client reconnects
  them automatically.
- A new NOLOGIN role (`devasya_invites`) must be provisioned (`make db-provision`; Neon:
  create it with the platform owner role).
- The role audit (`make db-audit`) snapshots every grant; the audit found and migration
  0005 fixed SECURITY DEFINER functions that still had PUBLIC EXECUTE (ownership had been
  transferred before the REVOKE ran) and stale API DML on `alembic_version` on old volumes.
