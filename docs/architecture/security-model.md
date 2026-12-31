# Security model

> **M2 update (2026-12-18):** JWT verification (API and collab), forced RLS with the
> isolation suite, the strict nonce-based CSP and the least-privilege worker/collab roles are
> implemented; see `authentication.md` and `rls-and-tenant-isolation.md`. The two legacy
> credentials were rotated by the operator and removed from local Git history (the GitHub
> remote still needs the force-push runbook; see the M1 security remediation notes).

Items marked **(M1)** are implemented and tested; the rest are the design that later
milestones implement.

## Authentication

- **Identity provider:** Supabase Auth. The browser uses the anon key only; the
  service-role key never reaches the browser or `NEXT_PUBLIC_*` variables.
- **API (M2):** verifies the Supabase JWT (signature against the project JWKS, `iss`,
  `aud`, `exp`) and builds a `Principal`. The boundary exists in M1 as the
  `AuthVerifier` protocol and the `require_principal` dependency, which **always returns
  401 `auth_not_configured`** until a verifier is configured (fail closed). No route uses
  it yet because no tenant data exists.
- **Collaboration (M1):** the Hocuspocus `onAuthenticate` hook rejects every
  connection, with or without a token, because no token verifier is configured. In M2 it
  verifies the JWT and checks workspace membership for the requested document before
  any document is loaded.

## Authorisation

- Workspace roles: `owner`, `editor`, `viewer` in `memberships`.
- Enforced twice: in API domain services, and in PostgreSQL RLS with forced policies on
  every tenant table (`database-strategy.md`).
- The application connects as `devasya_app` (`NOBYPASSRLS`, no DDL) **(M1 role created
  and privileges verified locally)**. Migrations run as `devasya_migrator`.
- MCP clients and agents act as the user who authorised them, with no extra privileges.

## AI safety

- AI writes are changesets that need approval and can be undone (`ai-architecture.md`).
- Content from documents, web pages and external MCP tools is untrusted input to the
  model. Tool calls are validated against Pydantic schemas, write tools only propose
  changes, and the agent's data access is limited to the user's RLS context.

## Transport and browser

- **CORS (M1):** explicit origin allow-list from `CORS_ALLOWED_ORIGINS`. In staging and
  production, settings validation rejects `*` and non-HTTPS origins.
- **Security headers (M1, web):** `X-Content-Type-Options: nosniff`,
  `Referrer-Policy`, `X-Frame-Options: DENY`, and a `Permissions-Policy` limiting the
  microphone to the app's own origin. A strict CSP follows once the editor's needs are
  known.
- HTTPS everywhere outside local development; WebSockets use WSS.

## Errors and logging (M1)

- One error envelope with a request ID. Unhandled exceptions return a generic message;
  the stack trace goes to the server log only.
- Settings hold secrets as `SecretStr`, so they never appear in logs or reprs.
- Health/readiness responses report check status without connection strings.
- OpenAPI docs (`/docs`, `/openapi.json`) are disabled when `APP_ENV=production`.
- `X-Request-ID` values from clients are validated (charset and length) before being
  logged or echoed.

## Secrets management

- **(M1)** `.env` and `.env.*` are Git-ignored except `*.example` templates, which hold
  placeholders and local-development-only values.
- **(M1)** `scripts/check-secrets.sh` runs in CI and fails on tracked `.env` files and
  common credential patterns, printing only file and line.
- Production secrets live in Fly.io secrets, Vercel environment variables and the Neon
  and Supabase consoles. Compose files contain no production secrets.

## Storage

Private Supabase buckets only. The API authorises access and returns short-lived signed
URLs. File type and size are validated at upload; object paths are prefixed by
workspace ID.

## Known exposure (found during M1)

The legacy prototype committed two live credentials (details in `docs/milestones/M1.md`,
"Security findings"). They were removed from the working tree in M1 but remain in Git
history. **Both must be rotated.** Rewriting history is optional once they are rotated
and is the repository owner's decision.

## Planned security tests

- Cross-workspace isolation suite (`database-strategy.md`).
- JWT verification tests: expired, wrong audience, wrong issuer, bad signature,
  unknown `kid`.
- Collaboration: unauthenticated and wrong-workspace connections are refused before
  `onLoadDocument`.
- Changeset tests: agents cannot apply changes without an approval record.

## M2.1 and M3 additions

- Live revocation: membership/page changes notify collab through transactional
  `pg_notify('devasya_access')`; sockets are closed and re-authenticated; token expiry is
  enforced server-side ([collaboration.md](collaboration.md)).
- Invitations: 256-bit one-time tokens, only SHA-256 hashes stored, token in the URL fragment,
  verified e-mail from Supabase Auth (`/auth/v1/user`), SECURITY DEFINER acceptance owned by
  the NOLOGIN role `devasya_invites`.
- Role audit (`make db-audit`) asserts the full grant matrix; migration 0005 removed PUBLIC
  EXECUTE from SECURITY DEFINER helpers and runtime DML on `alembic_version`.
- Knowledge: retrieval runs as `devasya_app` under RLS with explicit workspace filters;
  conversations are private to their creator; retrieved text is untrusted evidence; citations
  are validated against supplied evidence; no document, prompt or answer text in logs/traces.
