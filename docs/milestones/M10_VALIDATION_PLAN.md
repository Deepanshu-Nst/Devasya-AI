# M10 validation plan: multi-user, authentication, isolation

Status: **plan only.** Nothing in this document has been run yet, unless a row says so.
Context: `V0_V1_FINAL_REPORT.md`. That pass ran 64 of the 78 Playwright tests in a sandbox where
Chromium only starts with `--single-process`. That mode allows one browser context per browser,
so the 14 tests that open a second context (a second user) never ran. Real Supabase and Google
sign-in has never been exercised. Everything in the browser suite uses simulated auth.

Rules for whoever runs this plan:

- **Do not weaken authentication or authorization to make a test pass.** The mock Supabase
  Auth server (`apps/web/e2e/support/mock-auth-server.ts`) is test-only. It must never be
  pointed at by a staging or production deployment. A failing isolation test is a finding, not
  something to patch around in the test.
- The browser suite runs only on the isolated database `devasya_e2e` and Redis DB 1.
  `apps/web/playwright.config.ts` refuses any other database name. Never point anything at the
  development database `devasya`. Its roughly 23,934 old test workspaces stay untouched.
- No test in this plan calls a live LLM. The suite uses the mock LLM on :54330 and a dummy key.

---

## 1. Running the 14 outstanding browser tests on a normal machine

### 1.1 The 14 tests (verified against the current specs)

Line numbers and titles were checked against `apps/web/e2e/*.spec.ts`. None have shifted.

| # | Location | Title | Second context comes from |
|---|---|---|---|
| 1 | `collaboration.spec.ts:32` | edits sync through Yjs, survive reload and reach a second session | `newSignedInSession` twice |
| 2 | `collaboration.spec.ts:63` | offline edits are kept locally and synchronise after reconnecting | second session |
| 3 | `collaboration.spec.ts:92` | another user cannot open the document | users a and b |
| 4 | `mcp.spec.ts:139` | C: a read-only token cannot propose, and a foreign page id is not found | users a and b |
| 5 | `pages.spec.ts:111` | user B cannot open user A's page (not found) and never sees A's tree | users a and b |
| 6 | `responsible-ai.spec.ts:63` | a non-owner gets no access | owner d, `browser.newContext()` for b |
| 7 | `safety.spec.ts:91` | E4: another user's private content and conversations never appear | users a and b |
| 8 | `search.spec.ts:74` | C2: other users' workspaces never appear, and archived pages are excluded | users a and b |
| 9 | `sharing.spec.ts:95` | a user with another e-mail cannot accept, and the token is hidden from the URL | `browser.newContext()` for d |
| 10 | `sharing.spec.ts:111` | a user whose e-mail is not verified cannot accept | context for c |
| 11 | `sharing.spec.ts:126` | the invited user accepts, joins the workspace and collaborates | contexts for b and d |
| 12 | `sharing.spec.ts:167` | changing a member to viewer ends their edit access immediately | reuses b's context from :126 |
| 13 | `sharing.spec.ts:199` | removing a member revokes access to the workspace | reuses b's context from :126 |
| 14 | `sharing.spec.ts:223` | owners are protected and revoked invitations stop working | context for d |

**Correction to the V0/V1 report:** `sharing.spec.ts` is `test.describe.configure({ mode: "serial" })`
with shared state. Besides 167 and 199 (which need the guest context from 126), tests 95 and 126
also depend on `inviteB`, which only the first test, `:75` ("an owner sees an honest members screen
and creates a one-time link"), creates. 111 and 223 depend on the owner tab opened in `beforeAll`.
**Run `sharing.spec.ts` as a whole file.** Filtering it to single lines makes 95, 126, 167 and 199
fail for reasons that have nothing to do with the product.

### 1.2 Prerequisites

| Item | Requirement | Source |
|---|---|---|
| OS | macOS or Linux (CI uses `ubuntu-latest`) | `.github/workflows/ci.yml` |
| Node.js | `>=22.12.0`. `.nvmrc` says `22`. CI pins `22.22.1` | `package.json` `engines`, `.nvmrc`, CI `NODE_VERSION` |
| pnpm | `pnpm@10.20.0` (`packageManager`), via `corepack enable` | `package.json` |
| Python / uv | Python 3.12 (`.python-version`), uv 0.14+ (CI pins `0.14.0`) | `README.md`, CI |
| Docker | Docker with the Compose plugin, for Postgres 17 + pgvector on **:5433** and Redis on **:6379** | `infra/docker/compose.yaml`, `Makefile infra-up` |
| GNU Make | for the targets below | `README.md` |
| Playwright | `@playwright/test` 1.66.1, Chromium installed with `pnpm --filter @devasya/web exec playwright install --with-deps chromium` (`--with-deps` needs sudo on Linux; on macOS it is a no-op for deps) | `apps/web/package.json`, CI |
| Free ports | 3000 (web), 8000 (API), 1234 (collab), 54329 (mock auth), 54330 (mock LLM), 8124 (external MCP test server) | `playwright.config.ts` |

**Local models.** The API and worker run with `EMBEDDING_PROVIDER=local` and `RERANKER_PROVIDER=local`
by default:

- Install the inference extra: `cd apps/api && uv sync --locked --extra inference` (torch plus
  sentence-transformers, about 1 GB).
- `BAAI/bge-small-en-v1.5` and `cross-encoder/ms-marco-MiniLM-L-6-v2` are pinned by revision
  (`ml/src/devasya_ml/embeddings/spec.py`). They download from Hugging Face into
  `~/.cache/huggingface` on first load, because `local_files_only` defaults to false. The first
  run needs network access and is slower. CI caches that directory.
- Without a model cache, `E2E_EMBEDDING_PROVIDER=hash` swaps in the deterministic test double for
  embeddings. Report it if you use it, because the console line `[e2e] embeddings: HASH test
  double` changes what the run proves.

**Voice models are not needed for these 14 tests.** None of them uses voice. The API starts
normally without the `speech` extra, and `/voice/config` reports voice as unavailable. For the
full suite (`talk.spec.ts`, `v0v1-journeys.spec.ts` journeys 11 and 11b), also install
`cd apps/api && uv sync --locked --extra inference --extra speech`:

- faster-whisper `base.en` downloads itself on first load.
- Silero VAD comes with the package.
- Kokoro needs `kokoro-v1.0.int8.onnx` and `voices-v1.0.bin` in `~/.cache/devasya/kokoro/`
  (`docs/architecture/speech-providers.md`, `ml/speech/README.md`). **The repository does not
  document where to download these two files.** Copy them from a machine that has them, or
  fetch them from the kokoro-onnx project's release assets. This is a documentation gap.

**Environment.**

- `E2E_CHROMIUM_ARGS` **must be unset** (or empty) on a normal machine. `--single-process` is
  the reason these tests could not run. Check with `echo "${E2E_CHROMIUM_ARGS-unset}"`.
- Leave `E2E_REUSE_SERVERS` unset so Playwright starts every server with the mock-auth
  settings. Use `E2E_REUSE_SERVERS=1` only if you started all servers yourself with exactly the
  environment in `playwright.config.ts`.
- `apps/api/.env` may contain a real `LLM_API_KEY`. The config overrides it with
  `e2e-dummy-not-a-real-key` and sets the LLM base URL to the mock, so no quota is spent.

### 1.3 One-time setup

```sh
corepack enable
make setup                                   # pnpm install + uv sync (api, ml) + .env templates
(cd apps/api && uv sync --locked --extra inference)
pnpm --filter @devasya/web exec playwright install --with-deps chromium
make infra-up                                # Postgres :5433 + Redis :6379, waits for healthy
make db-provision                            # only for a volume created before M2/M2.1 (idempotent)
./scripts/e2e-db.sh ensure                   # create + migrate devasya_e2e only
```

Optional: `make e2e-db-reset` drops and recreates **only** `devasya_e2e`. Earlier runs leave
data behind; the V0/V1 report saw duplicate pages for user "a". A clean database makes
failures easier to read. `scripts/scratch-db.sh` refuses any other name.

### 1.4 Commands

All commands run from the repository root. Playwright starts mock auth, the API, mock LLM, both
ARQ workers, the external MCP test server, collab and a **production build** of the web app
(`pnpm build && pnpm start`).

The 13 non-sharing tests by line, plus the whole sharing file:

```sh
unset E2E_CHROMIUM_ARGS E2E_REUSE_SERVERS
pnpm --filter @devasya/web exec playwright test \
  e2e/collaboration.spec.ts:32 e2e/collaboration.spec.ts:63 e2e/collaboration.spec.ts:92 \
  e2e/mcp.spec.ts:139 e2e/pages.spec.ts:111 e2e/responsible-ai.spec.ts:63 \
  e2e/safety.spec.ts:91 e2e/search.spec.ts:74 \
  e2e/sharing.spec.ts
```

This runs 15 tests: the 14 plus `sharing.spec.ts:75`, which the others need. The literal
14-line form below also works, but expect 95, 126, 167 and 199 to fail on missing state,
because `:75` doesn't run:

```sh
pnpm --filter @devasya/web exec playwright test \
  e2e/collaboration.spec.ts:32 e2e/collaboration.spec.ts:63 e2e/collaboration.spec.ts:92 \
  e2e/mcp.spec.ts:139 e2e/pages.spec.ts:111 e2e/responsible-ai.spec.ts:63 \
  e2e/safety.spec.ts:91 e2e/search.spec.ts:74 \
  e2e/sharing.spec.ts:95 e2e/sharing.spec.ts:111 e2e/sharing.spec.ts:126 \
  e2e/sharing.spec.ts:167 e2e/sharing.spec.ts:199 e2e/sharing.spec.ts:223
```

The whole files (adds the single-user tests in the same specs):

```sh
pnpm --filter @devasya/web exec playwright test \
  e2e/collaboration.spec.ts e2e/mcp.spec.ts e2e/pages.spec.ts e2e/responsible-ai.spec.ts \
  e2e/safety.spec.ts e2e/search.spec.ts e2e/sharing.spec.ts
```

The full suite (78 tests): `make e2e` runs `./scripts/e2e-db.sh ensure` and then
`pnpm --filter @devasya/web test:e2e`.

**Cross-spec state.** The suite is `fullyParallel` with 3 local workers, and specs share mock
users a–f:

- `responsible-ai.spec.ts:63` makes b an editor in d's workspace.
- `safety.spec.ts` relies on d's workspace having no pages.
- `sharing.spec.ts` adds b to a's workspace and then removes b.

If an isolation test fails, rerun it alone with `--workers=1` after `make e2e-db-reset` before
you call it a product bug.

**Headed and debug runs.**

```sh
pnpm --filter @devasya/web exec playwright test e2e/pages.spec.ts:111 --headed --workers=1
pnpm --filter @devasya/web exec playwright test e2e/sharing.spec.ts --debug       # Inspector, step through
pnpm --filter @devasya/web exec playwright test e2e/sharing.spec.ts --ui          # UI mode
pnpm --filter @devasya/web exec playwright test <...> --trace on                  # always record traces
```

**Reports and traces.**

- Locally the reporter is `list`, so results go to the terminal. With `CI=1` it is `github` plus
  `html`, written to `apps/web/playwright-report/` (`open: never`).
- Add `--reporter=list,html` to get the HTML report locally, then open it with
  `pnpm --filter @devasya/web exec playwright show-report`.
- Failure artefacts go to `apps/web/test-results/`. Both folders are git-ignored.
- `trace: "on-first-retry"` with `retries: 0` locally means **no traces are recorded** unless
  you pass `--trace on` or `--retries=1`.
- Open a trace with `pnpm --filter @devasya/web exec playwright show-trace apps/web/test-results/<test>/trace.zip`.

**Expected duration (estimate, not measured).**

- First run: 2–5 minutes for the web production build, plus the first model download.
- The tests themselves take about 5–10 minutes. Each one allows 120 s, and `mcp.spec.ts:139`
  allows 180 s, because indexing and the first model load are slow.
- `make e2e` on a warm cache: roughly 15–30 minutes.
- Write the measured times into the results section.

### 1.5 What "pass" means

- All 15 tests (the 14 plus `sharing:75`) report `passed` with `retries: 0`, on two consecutive
  runs, with `E2E_CHROMIUM_ARGS` unset and the console line showing `embeddings: REAL local
  model`.
- A pass with `--retries` > 0 counts as **flaky**, not passed. Record it.
- `talk.spec.ts:318` (barge-in) was flaky once in the sandbox. Run it 5 times with
  `--repeat-each=5` as part of `make e2e`.
- Each passing test proves the behaviour in its title through the real web app, API, Postgres
  RLS, collab server and Yjs. Two things are simulated: identities come from the mock OAuth
  chooser, and answers come from the mock LLM.

### 1.6 Triage

1. Reproduce alone: `--workers=1 --trace on`, after `make e2e-db-reset`.
2. Open the trace. Check the network tab for the API status code: 404 vs 403 vs 401 tells you
   whether the failure is membership, role or authentication. Check the console for CSP errors
   and the WebSocket frames to collab (:1234) for `permission-denied` closes.
3. Read the server output. Playwright prefixes each web server's logs with its `name`
   (`api`, `collab`, `worker …`).
4. Classify the failure:
   - **(a) harness/environment:** ports, model download, a stale `devasya_e2e`.
   - **(b) cross-spec state:** passes alone.
   - **(c) product bug:** a different user saw data, or an action that should be refused was
     allowed.
   - (c) blocks launch. Fix the product, never the assertion.
5. "Target page, context or browser has been closed" on a normal machine means
   `E2E_CHROMIUM_ARGS` is still set.

---

## 2. Real Supabase and Google sign-in (manual, production-like)

The implementation is described in `docs/architecture/authentication.md` and
`docs/decisions/0002-authentication-and-tenant-isolation.md`. Relevant code:

- **API:** `apps/api/src/devasya_api/auth/` (`jwks.py`, `verifier.py`, `dependencies.py`
  `require_principal`, `email_verification.py`).
- **Web:**
  - Supabase clients: `apps/web/src/lib/supabase/{client,server,proxy}.ts`
  - Proxy: `apps/web/src/proxy.ts`
  - OAuth callback and sign-out routes: `apps/web/src/app/auth/callback/route.ts`,
    `apps/web/src/app/auth/sign-out/route.ts`
  - Auth helpers: `apps/web/src/lib/auth/{safe-redirect,session-guard,same-origin,clear-user-data,route-access,claims}.ts`
  - Invite page: `apps/web/src/app/invite/page.tsx`
- **Collab:** `apps/collab/src/{jwt,auth,authorization}.ts` and `apps/collab/src/access/*`
  (live re-check, LISTEN `devasya_access`).

### 2.1 Environment

Use a **dedicated staging** Supabase project and a staging database. Do not use the developer's
`devasya` database or a production database.

- Set `APP_ENV=staging` on the API. The config then enforces https for `SUPABASE_URL`, rejects
  `*` and non-https values in `CORS_ALLOWED_ORIGINS`, and requires explicit database URLs
  (`apps/api/src/devasya_api/core/config.py`).
- Production-like collab (`COLLAB_ENV`) requires https origins and the access listener.

### 2.2 Supabase project settings

1. Authentication → Sign In / Providers → **Google**: enabled, with the client id and secret
   from step 2.3. The secret stays in Supabase, never in this repo.
2. **Anonymous sign-ins: disabled.** The API and collab reject `is_anonymous` tokens anyway.
3. Authentication → URL Configuration:
   - **Site URL** = the staging `NEXT_PUBLIC_SITE_URL`.
   - **Redirect URLs** include `${NEXT_PUBLIC_SITE_URL}/auth/callback`. For local testing
     against the staging project, also add `http://localhost:3000/auth/callback`.
   - Add nothing broader (no wildcards across domains).
4. Project Settings → JWT signing keys: **asymmetric (ES256 or RS256)**, so that
   `/auth/v1/.well-known/jwks.json` serves the public key. Leave `SUPABASE_JWT_LEGACY_SECRET`
   unset. HS256 is only for legacy projects and never belongs in web.
5. Email: Google accounts arrive with a verified e-mail. Invitation acceptance reads the e-mail
   from `GET /auth/v1/user` (`email_verification.py`), not from JWT claims.

### 2.3 Google Cloud OAuth client

- Google Cloud console → APIs & Services → Credentials → OAuth client ID, type **Web
  application**.
- Authorised redirect URI: `https://<project-ref>.supabase.co/auth/v1/callback`. This is
  Supabase's callback, not the web app's.
- Authorised JavaScript origin: the staging site URL.
- OAuth consent screen: while the app is in "Testing", add the test Google accounts as test
  users. You need at least **three Google accounts**: A (owner), B (invitee), C (outsider).

### 2.4 Environment variables (names only, never values)

| Service | Auth-related variables |
|---|---|
| Web (`apps/web`, build time, all public) | `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` (publishable `sb_publishable_…`, **never** service-role or secret), `NEXT_PUBLIC_SITE_URL`, `NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_COLLAB_URL` |
| API (`apps/api`) | `APP_ENV`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` (invitation e-mail check), optional `SUPABASE_JWT_ISSUER`, `SUPABASE_JWKS_URL`, `SUPABASE_JWT_AUDIENCE`, `SUPABASE_JWT_ALGORITHMS`, `JWKS_CACHE_TTL_SECONDS`, `JWKS_FETCH_TIMEOUT_SECONDS`, `JWT_LEEWAY_SECONDS`; `WEB_APP_URL` (invite links), `CORS_ALLOWED_ORIGINS`, `COLLAB_INTERNAL_URL`, `COLLAB_INTERNAL_SECRET`, `MCP_SERVER_ENABLED`, `MCP_TOKEN_TTL_DAYS`, `MCP_ENCRYPTION_KEYS`; `EVAL_DASHBOARD_ENABLED` must be false (refused in production) |
| Collab (`apps/collab`) | `COLLAB_AUTH_MODE=supabase`, `SUPABASE_URL`, optional `SUPABASE_JWT_ISSUER`, `SUPABASE_JWKS_URL`, `SUPABASE_JWT_AUDIENCE`, `SUPABASE_JWT_ALGORITHMS`; `COLLAB_ALLOWED_ORIGINS`, `COLLAB_DATABASE_URL` (role `devasya_collab`), `COLLAB_LISTENER_ENABLED`, `COLLAB_AUTHZ_RECHECK_MS`, `COLLAB_AUTHZ_MAX_STALENESS_MS`, `COLLAB_INTERNAL_SECRET` |

Before starting, run `make doctor` against the staging configuration. It prints capability
names, never values.

### 2.5 Token verification expectations

The API (`verifier.py`) and collab (`jwt.ts`) each verify the token themselves:

- Signature via JWKS, with algorithms on the allow-list (default `ES256,RS256`).
- `iss` = `${SUPABASE_URL}/auth/v1`, `aud` = `authenticated`, plus `exp`, `nbf` and `iat`.
- `sub` is a canonical UUID, `role = authenticated`, and `is_anonymous` is not true.
- JWKS cache: 600 s in the API, 10 minutes in collab. An unknown `kid` triggers at most one
  refresh every 30 s.
- API responses: `401 unauthorized`, `invalid_token` or `token_expired`, each with
  `WWW-Authenticate: Bearer`. If the JWKS can't be fetched, the API answers
  `503 auth_unavailable`.
- Collab closes rejected sockets with a generic `permission-denied`.

### 2.6 Checklist

Record every step as **action → expected → evidence**. Evidence means screenshots, HAR files
with tokens redacted, API status codes, and the SQL row counts noted. Never paste tokens or
cookies into the report.

| # | Action | Expected | Evidence |
|---|---|---|---|
| 1 | Account A opens `/ask` signed out | Redirect to `/sign-in?next=%2Fask` | Screenshot, URL |
| 2 | A clicks "Continue with Google" and completes consent | Google → Supabase → `/auth/callback?code=…` → lands on `/ask`. `POST /api/v1/me/bootstrap` returns 200. A personal workspace exists with A as owner | HAR (redacted), workspace name in the sidebar, `SELECT count(*) FROM memberships WHERE user_id=<A sub>` = 1 owner row (run as the migrator role on staging) |
| 3 | Reload, then open a second tab | Still signed in, no second workspace (bootstrap is idempotent) | Row count unchanged |
| 4 | Inspect cookies | `sb-*` cookies are `SameSite=Lax`, `Secure` on https, and **not HttpOnly** (by design). Nothing in `localStorage`. The CSP header has a nonce | DevTools screenshot |
| 5 | Session refresh: keep the tab open past the access-token lifetime (Supabase default 1 h; a staging project may lower it), then act | The proxy or the client refreshes silently. An API 401 leads to one refresh and a retry, then success | Network log: one `token?grant_type=refresh_token`, then a 2xx |
| 6 | Expiry: revoke the session in the Supabase dashboard (or wait past the refresh-token lifetime), then act | The second 401 signs the user out and redirects to `/sign-in`. The query cache and offline docs are cleared | Screenshot. IndexedDB is empty for the doc cache |
| 7 | Sign-out (menu) | `POST /auth/sign-out` (same-origin only). Redirect to `/sign-in`. Back button and a direct page URL both redirect to sign-in | Screenshot. `GET /auth/sign-out` returns 405; a cross-origin POST is refused |
| 8 | Token tampering: copy A's access token and call `GET /api/v1/me` with (a) one payload character changed, (b) `alg` set to `HS256`/`none`, (c) an expired token, (d) a token from **another** Supabase project | (a), (b) and (d) return 401 `invalid_token`; (c) returns 401 `token_expired`. Collab closes the socket with `permission-denied` for the same tokens | curl status codes, collab close codes |
| 9 | Account C signs in (separate browser profile) | C gets their own workspace. C's page tree, search, conversations, Review and graph show none of A's data. A's page URL and conversation URL show "not found" for C | Screenshots for each surface |
| 10 | Invite: A (owner) → Settings → Members → invite B's Google e-mail as **editor** | A one-time link is shown once. The URL is `/invite#token=…` (token in the fragment) | Screenshot |
| 11 | C opens B's link | "Wrong account". C does not become a member | Screenshot, membership count |
| 12 | B opens the link and accepts | B joins as editor. The token is removed from the URL. Reusing the link shows "Invitation already used" | Screenshot |
| 13 | A and B edit the same page | Changes sync both ways live | Screen recording |
| 14 | A sets B to **viewer** while B has the page open | B's editor turns read-only without a reload ("View only"). B's typed text never reaches A. Through the API, B gets `403` on page create/rename, changeset approve/reject/undo and `/captures`, and an MCP `propose` token can't be minted. The chat composer blocks "save" and "task" with "You have view-only access" | Screenshots, API status codes |
| 15 | Viewer B starts an agent run through the API directly (`POST /workspaces/{ws}/agent/runs`) | **Decide the policy first**, see gap G3. Current behaviour: 202, the run reads, and any write tool fails with `forbidden`. No changeset is created | Run detail, `changesets` count |
| 16 | A removes B while B has (a) a page open, (b) a voice session active, (c) an MCP token | (a) The collab socket closes and the page shows "not found". (b) B's next voice turn fails, see gap G2 for what happens to the open socket. (c) B's MCP token is rejected on the next call | Screenshots, collab close event, MCP error |
| 17 | MCP tokens: A mints a read token in workspace W1, then calls `get_page` for a W2 page | `not_found`. The token never acts outside W1. `create_page` returns `insufficient_scope` | MCP client output |
| 18 | Safe redirect: sign in through `/sign-in?next=` with `//evil.example`, `/%2F%2Fevil.example`, `/%5Cevil.example`, `https://evil.example`, `/auth/callback` | Every one lands on `/ask` (`DEFAULT_NEXT_PATH`). A valid `/pages/<id>` is honoured | URLs after login |
| 19 | Owner protection | No management menu on the owner row. A last-owner demotion through the API returns 409 | Screenshot, status code |
| 20 | Revoke a pending invite, then open it | "Invitation revoked" | Screenshot |

Steps 9–20 repeat what the 14 browser tests check with simulated identities. Here they are
checked with real Google identities and real Supabase tokens.

---

## 3. Isolation, sessions and permissions review

Method: I read the enforcing code and matched each control to the tests that assert it. The
API integration suite passed in full in V0/V1 (504 passed), so its tests count as passing. The
collab suite (`apps/collab/tests`, 268 passed in M9) **was not rerun in V0/V1**, so collab rows
say "M9".

Status key:

- **V** = verified by an automated test that passed in the V0/V1 validation
- **V(M9)** = automated test, last passed in M9
- **B14** = covered in the browser only by the 14 unrun tests
- **N** = not covered

| Control | Where enforced | Tests | Status |
|---|---|---|---|
| JWT verification (signature, iss, aud, exp, alg allow-list, anonymous) | `auth/verifier.py`, `auth/jwks.py`, `auth/dependencies.py:require_principal` | `tests/unit/test_jwt_verifier.py`, `test_jwks_cache.py`, `test_auth.py`, `test_auth_http.py` | V |
| Collab JWT verification and document authorization | `apps/collab/src/jwt.ts`, `auth.ts:authenticateConnection`, `authorization.ts:PostgresDocumentAuthorizer` | `apps/collab/tests/auth.test.ts`, `jwt.test.ts`, `collab.integration.test.ts` "rejections" (signature, expiry, iss/aud, anonymous, non-member, page id under another workspace) | V(M9). Browser: `collaboration:92` B14 |
| RLS on every tenant table, forced, app role not owner or BYPASSRLS | migrations `0002`–`0008` (`app_security.member_role`, `current_user_id`, `shares_workspace`) | `test_tenant_isolation.py::test_meta_every_public_table_has_forced_rls`, `test_meta_app_role_is_not_owner_superuser_or_bypassrls`, `test_role_audit.py` | V |
| Request context per transaction (`set_config(..., true)`), no pool leakage | `db/rls.py:set_request_context`, `ask/pipeline.py` / `db/tenant.py` `tenant_transaction` | `test_tenant_isolation.py::test_15_pool_reuse_cannot_leak_context`, `test_08_*` (no or malformed context fails closed), `test_09_*` (workspace hint not trusted) | V |
| Cross-workspace reads: pages, blocks, documents, embeddings | RLS plus `services/pages.py` `require_permission` | `test_tenant_isolation.py::test_03/04/07/14`, `test_knowledge_security_rls.py` | V. Browser: `pages:111`, `collaboration:92` B14 |
| Search isolation and archived exclusion | `retrieval/service.py` (`require_permission` READ) plus RLS | `test_search_api.py::test_non_member_gets_404_and_other_workspace_data_is_unreachable`, `test_archived_pages_do_not_appear`, `test_revoked_membership_loses_search_immediately` | V. Browser: `search:74` B14 |
| Ask and conversations private to their author | `services/conversations.py:_owned`, `assert_can_ask` | `test_conversations_api.py::test_other_member_cannot_read_or_delete`, `test_revoked_member_loses_access`; `test_ask_*`; `security-evaluate` cross-workspace set | V. Browser: `safety:91` B14 |
| Role matrix (viewer cannot create, rename, move or archive pages) | `domain/roles.py`, `services/access.py:require_permission`, RLS | `test_tenant_isolation.py::test_11_*` (HTTP and SQL), `test_workspace_page_api.py::test_editor_can_create_and_modify` | V |
| Privilege escalation (self-promotion, owner protection, last owner) | `services/members.py`, triggers `memberships_protect_owner`, `memberships_keep_last_owner` | `test_tenant_isolation.py::test_10`, `test_owner_membership_cannot_be_demoted_or_removed`; `test_members_api.py::test_self_promotion_is_impossible`, `test_last_owner_trigger_rejects_demotion` | V. Browser: `sharing:223` B14 |
| Member management owner-only, e-mails hidden from non-owners | `services/members.py` (MANAGE_MEMBERS) | `test_members_api.py::test_editor_and_viewer_cannot_manage`, `test_non_owners_do_not_see_emails`, `test_cross_workspace_isolation` | V. Browser: `sharing:75` passed, `sharing:126` B14 |
| Invitations: owner-only, hashed token, e-mail match, verified e-mail, one-time, revocation, expiry, race | `services/invitations.py`, `app_security.accept_invitation` / `preview_invitation`, `auth/email_verification.py` | `test_invitations_api.py` (all 17, incl. `test_accept_error_matrix`, `test_concurrent_accept_by_two_users_only_one_wins`, `test_token_hash_is_not_selectable_by_the_app_role`) | V. Browser: `sharing:95/111/126/223` B14 |
| Revocation and role change end live collab sockets | `apps/collab/src/access/{listener,recheck,registry}.ts`, trigger `notify_membership_change` | `apps/collab/tests/access.integration.test.ts` B, C, D cases; `test_members_api.py::test_membership_changes_notify_collab_after_commit`, `test_remove_member_revokes_access_immediately` | V(M9) collab, V API. Browser: `sharing:167/199` B14 |
| Viewer connection to collab is read-only | collab `auth.ts` grant role, `access` | `collab.integration.test.ts` "viewer connects read-only…", `access.integration.test.ts` "viewer updates are neither applied nor persisted" | V(M9). Browser: `sharing:167` B14 |
| Changesets: propose, approve, reject and undo need EDIT_PAGES; private to the actor; demoted actor cannot decide | `services/changesets.py` (`propose` ~L255, `approve` ~L483, `reject` ~L522, `undo` ~L543) | `test_changesets_api.py::test_viewer_cannot_propose`, `test_non_member_gets_404_everywhere`, `test_changesets_are_private_to_their_actor`, `test_demoted_actor_cannot_decide` | V |
| Agent tool permissions (read tools for viewers, write tools refuse) | `tools/workspace.py` (READ at call time), proposals → `changesets.propose` (EDIT_PAGES), `tools/registry.py` permission classes | `test_tools_workspace.py::test_viewer_can_use_read_tools`, `test_other_tenants_cannot_be_read`; `test_safety_db.py::test_removed_member_loses_graph_and_agent_access`; `make security-evaluate` tool denial | V |
| Agent runs private to the creator | `agents/service.py` `_owned_row`, `list_runs` filtered by `user_id` | `test_agent_api.py::test_non_member_cannot_create_or_list`, `test_other_users_run_is_404_everywhere`, `test_sse_for_another_users_run_is_404` | V |
| Viewer cannot start tasks | **Web only:** `apps/web/src/features/ask/use-chat-actions.ts:actionBlocker` blocks viewers. **The API allows it:** `agents/service.py:create_run` checks READ_WORKSPACE only, by design ("Viewers may run agents (read tools only)", `m4-m5-integration-contract.md`) | Web unit tests for `actionBlocker`. No API test asserting viewer runs stay read-only end to end | Partly. See G3 |
| Capture endpoint (`POST /workspaces/{ws}/captures`) needs EDIT_PAGES | `services/capture.py:create_capture` → `services/pages.create_page` (EDIT_PAGES) | `test_workspace_home_m9.py::test_capture_validation_and_permissions` (viewer 403, outsider 404) | V |
| Conversation actions (`POST /conversations/actions`) | `services/conversations.py:record_action` → `assert_can_ask` (READ). The page must be live in the workspace; the run must be the caller's | `test_conversation_actions.py::test_ids_from_other_workspaces_or_users_are_not_found` (foreign page, foreign run, foreign conversation, outsider) | V for isolation. **N for role.** See G1 |
| Voice session creation and ticket | `api/v1/voice.py:create_session` (`assert_can_ask`), `voice/tickets.py` (single-use GETDEL, 30 s TTL), `voice/ws.py` (origin check, first-message ticket auth) | `test_voice_realtime.py::test_config_session_creation_and_ticket_storage`, `test_non_member_and_unconfigured_and_caps`, `test_websocket_auth_failures`; `test_voice_sessions_fake.py::test_two_users_do_not_see_each_other` | V |
| Voice session after a membership change | Per turn: `conversations.start_turn` → `_owned` → `require_permission`, plus RLS. Socket lifetime: `voice/session.py:_watchdog` (token `exp`, 900 s session timeout, 120 s idle) | No test for revocation during an open session | **N.** See G2 |
| MCP tokens: one workspace, scope, role at call time, removal, expiry, revocation | `mcp/tokens.py`, `app_security.resolve_mcp_token`, MCP server | `test_mcp_server.py::test_a_token_only_ever_acts_in_its_own_workspace`, `test_read_scope_cannot_see_or_call_write_tools`, `test_role_is_checked_at_call_time_not_at_token_creation`, `test_token_of_a_removed_member_is_rejected`, `test_revoked_token_stops_working`, `test_expired_token_is_rejected`, `test_supabase_jwts_are_not_accepted_on_the_mcp_endpoint`, `test_token_api_is_private_to_the_owner_of_the_token` | V. Browser: `mcp:139` B14 |
| MCP client connections: members read, owners manage; invocation audit visibility | `mcp/connections.py` (`_MEMBER` / `_OWNER_ONLY`). RLS `tool_invocations_select` (own rows, or owner sees all) | `test_mcp_connections.py::test_members_read_but_only_owners_change_connections` | V |
| Responsible-AI dashboard owner-only (404 for others) | `api/v1/responsible_ai.py:require_owner` | `test_responsible_ai_api.py`; `test_safety_db.py::test_member_records_event_only_owner_reads_and_details_are_sanitized` | V. Browser: `responsible-ai:63` B14 |
| Evaluation dashboard allow-list, refused in production | `api/v1/evaluation.py:require_dashboard`, `core/config.py` validator | `test_evaluation_api.py` | V |
| Bootstrap idempotent, one personal workspace | `services/workspaces.py:bootstrap` (advisory lock) | `test_workspace_page_api.py::test_me_before_bootstrap_is_404_then_bootstrap_is_idempotent`, `test_concurrent_bootstrap_yields_one_personal_workspace` | V. Real Google: N |
| Web session: route protection, sign-out, 401 refresh then sign-out, cache clearing, safe redirect | `src/proxy.ts`, `lib/supabase/proxy.ts`, `app/auth/*`, `lib/api/client.ts`, `lib/auth/*` | `auth.spec.ts` (9, mock auth), `src/lib/auth/*.test.ts`, `src/lib/api/client.test.ts` ("refreshes once on 401…", "signs the user out after a second 401") | V (mock). Real Supabase: N |
| CSP nonce | web proxy | `security.spec.ts` (3) | V |

### Gaps found

None of these is a confirmed cross-tenant leak. Every one stays inside a workspace the caller
is a member of, or concerns tests and documentation.

- **G1 (low): viewers can add "Saved as a page" action rows that point at any live page.**
  `services/conversations.py:record_action` (L450–) only calls `assert_can_ask`, which checks
  READ_WORKSPACE. For `action="capture"` it does not check that the caller can edit, or that
  the caller created the page. The row goes into the caller's own conversation only, and its
  text is generated by the server from the stored title. So the impact is a misleading
  "Saved as a page" row in a viewer's own history, not a write to shared data. No test covers
  a viewer calling `/conversations/actions`. Suggested fix: require EDIT_PAGES for
  `capture` (a viewer cannot capture anyway) and add a viewer case to
  `test_conversation_actions.py`.
- **G2 (medium): a voice WebSocket stays open after the user is removed from the workspace.**
  **Status: fixed in the final completion pass** (`voice/access.py`, tests in
  `test_voice_sessions_fake.py` and `tests/unit/test_voice_access.py`; see
  `V0_V1_FINAL_REPORT.md`). Original finding:
  `voice/session.py:_watchdog` ends the session only on token `exp`, the 900 s session timeout
  or the 120 s idle timeout. Each new turn re-checks membership (`start_turn` → `_owned` →
  `require_permission`) and RLS, so a removed member gets no new answers or data. Two things
  are not checked:
  - An answer or TTS stream already in flight at the moment of removal continues.
  - The socket and its slot stay open until a timeout.

  This is unlike collab, which closes live sockets on revocation through LISTEN. No test covers
  it. Suggested fix: subscribe voice sessions to the same membership notifications, or
  re-check membership on every turn and close the socket on 404. Add an integration test.
- **G3 (low, policy decision): "viewer cannot start tasks" is enforced only in the web app.**
  **Status: decided and enforced in the final completion pass.** Viewers may start read-only
  tasks on every surface; the server never offers them a proposing tool and only editors can
  approve. Tests: `test_voice_delegate.py::test_viewer_voice_task_is_read_only`,
  `sharing.spec.ts` (G3 step). Original finding:
  The API's `agents/service.py:create_run` lets viewers start runs on purpose (read-only tools;
  `docs/architecture/m4-m5-integration-contract.md` L64). The web composer blocks it
  (`use-chat-actions.ts:actionBlocker`). Writes are still refused server-side
  (`test_changesets_api.py::test_viewer_cannot_propose`), so no data can change. Two things are
  unclear:
  - Whether voice delegate for a viewer goes through the same `actionBlocker`. The voice path
    calls the same client handlers, but no test asserts it for a viewer.
  - Which behaviour is the product's intent.

  Decide, then either document "viewers may run read-only tasks" in the user-facing copy, or
  add an EDIT_PAGES check to `create_run` (and the voice delegate path) with a test.
- **G4 (test-harness): the sharing tests depend on each other more than the V0/V1 report says.**
  `sharing.spec.ts:95` and `:126` depend on `:75`, not only `:167` and `:199` on `:126`.
  Run the file as a whole (section 1.4).
- **G5 (test-harness): specs share mock users while running in parallel.**
  `responsible-ai.spec.ts:63` changes d's workspace membership, and `safety.spec.ts` assumes
  d's workspace is empty. Under `fullyParallel` with 3 workers, a failure may be cross-spec
  interference. Triage with `--workers=1` (section 1.6). A lasting fix would give each spec its
  own mock users.
- **G6 (verification): the collab suite was not rerun in the V0/V1 pass.** The live-revocation
  and viewer read-only guarantees rest on the M9 run of `apps/collab/tests`, 268 passed. Before
  launch, rerun `pnpm --filter @devasya/collab test` on the isolated database (it reads
  `TEST_COLLAB_DATABASE_URL`).
- **G7 (docs): the Kokoro model source is undocumented.** Section 1.2 has the details. It only
  matters for the voice specs, not the 14.
- **G8 (not covered): real Supabase and Google.** None of the automated layers runs against a
  real Supabase project. Section 2 is the only coverage, and it is manual.

---

## 4. Verified vs mock-tested vs unverified

- **Verified:** real components, an automated test passed in V0/V1 (or M9 where marked).
- **Mock-tested:** passed, but with simulated identity (mock Supabase Auth issuing real ES256
  tokens) or a simulated LLM.
- **Unverified:** not run.

| Area | Verified | Mock-tested | Unverified |
|---|---|---|---|
| Authentication | API JWT verification incl. rotation, JWKS outage and HS256 on/off (unit plus HTTP integration). Collab JWT rejections (M9). Web redirect validation, 401 refresh, cache clearing (vitest) | Sign-in, sign-out, protected routes and unsafe `next` in the browser (`auth.spec.ts`, 9 passed): PKCE, refresh and logout against the mock GoTrue | Google OAuth, the real Supabase project, real JWKS and key rotation, refresh-token expiry and dashboard session revocation in a browser (section 2, steps 1–8) |
| Multi-user collaboration | Yjs sync, persistence and viewer read-only at collab level (M9 collab integration). API ↔ collab document service | Single-user editor journeys in the browser | Two browser sessions syncing and offline reconnect (`collaboration:32`, `:63`), cross-user document denial (`collaboration:92`), all B14. Real-identity editing (section 2, step 13) |
| Sharing and invitations | Full invitation API matrix (17 tests), members API, triggers | Owner members screen and invite link creation (`sharing:75`) | Wrong-account, unverified-e-mail, accept, role change, removal and revoked-invite flows in the browser (`sharing:95–223`, B14). Real Google e-mails (section 2, steps 10–12, 20) |
| Permissions | Role matrix in the service layer and RLS, changeset approval roles, agent tool denial, MCP scope and role at call time, owner-only dashboards, privilege-escalation triggers, role audit | Browser checks on owner-only screens that passed (`responsible-ai:14`) | Non-owner dashboard denial (`responsible-ai:63`), MCP read-only token in the browser (`mcp:139`), viewer `/conversations/actions` (G1), the viewer task policy end to end incl. voice (G3) |
| Sessions | Request-context isolation per transaction and no pool leak; voice ticket single-use and TTL; collab lease expiry and live re-check (M9) | Browser session lifecycle with mock tokens (3600 s TTL by default, `MOCK_AUTH_ACCESS_TTL_SECONDS`) | Voice socket after revocation (G2), real Supabase refresh and expiry (section 2, steps 5–6), sign-out across tabs with real cookies |
| Workspace isolation | Cross-workspace RLS on all tables, search, Ask, conversations, embeddings, graph, MCP tokens, agent runs (API integration plus `security-evaluate`) | Single-user browser journeys | Two-user browser isolation (`pages:111`, `safety:91`, `search:74`, B14). Isolation between real Google accounts (section 2, step 9) |

## 5. Exit criteria for M10

1. The 15 tests from section 1.4 pass twice on a normal machine with `E2E_CHROMIUM_ARGS`
   unset. `make e2e` passes all 78 tests with no retries, and `talk.spec.ts:318` passes 5 of 5.
2. `pnpm --filter @devasya/collab test` passes on the isolated database (G6).
3. Every step of the section 2 checklist passes against a staging Supabase project with real
   Google accounts, with evidence attached and no secrets in the report.
4. G2 has a decision and, if fixed, a test. G1 and G3 are decided (fixed or documented).
5. Results are recorded in an M10 report: commands, measured durations, embedding provider
   used, and flakes.
