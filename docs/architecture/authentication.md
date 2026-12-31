# Authentication

Status: implemented in M2. Decision record: `docs/decisions/0002-authentication-and-tenant-isolation.md`.
Binding claim rules: `docs/architecture/m2-integration-contract.md`, section 1.

## Trust boundaries

```
Browser ──(Google OAuth via Supabase, PKCE)──► Supabase Auth ──► access token (JWT)
   │  session cookies (@supabase/ssr)
   ├──► Next.js proxy + server layout: getClaims() verifies the JWT (JWKS)   [routing only]
   ├──► FastAPI: Authorization: Bearer <JWT>, verified with PyJWT + JWKS      [authoritative]
   └──► Hocuspocus: provider `token`, verified with jose + JWKS               [authoritative]
                       │
                       ▼
   Postgres: set_config('app.user_id', <verified sub>, true) → RLS policies
```

- The browser is untrusted. Hiding UI never grants or denies access; the API, the collab
  server and Postgres RLS decide.
- Each server verifies the token itself. Nobody trusts a user id from a request body, a
  URL, a document name or `user_metadata`.
- Supabase Auth and Neon are separate. Postgres never reads `auth.users`; `users.id` is the
  verified `sub`.

## Web (apps/web)

| Piece                     | File                                                                              |
| ------------------------- | --------------------------------------------------------------------------------- |
| Browser client            | `src/lib/supabase/client.ts` (`createBrowserClient`)                              |
| Server client             | `src/lib/supabase/server.ts` (`createServerClient`, `getAll`/`setAll` cookies)    |
| Session refresh + routing | `src/proxy.ts` → `src/lib/supabase/proxy.ts` (Next 16 proxy convention)           |
| Sign-in page              | `src/app/sign-in/` ("Continue with Google", loading and error states)             |
| OAuth callback            | `src/app/auth/callback/route.ts` (`exchangeCodeForSession`)                       |
| Sign-out                  | `src/app/auth/sign-out/route.ts` (POST only, same-origin check, `scope: "local"`) |
| Redirect validation       | `src/lib/auth/safe-redirect.ts`                                                   |
| Protected layout          | `src/app/(app)/layout.tsx` (re-verifies with `getClaims()`)                       |
| Cache/offline cleanup     | `src/lib/auth/clear-user-data.ts`                                                 |

Flow:

1. `/sign-in` calls `signInWithOAuth({ provider: "google", options: { redirectTo:
${NEXT_PUBLIC_SITE_URL}/auth/callback?next=<path> } })`. PKCE is used; the verifier
   is kept in a cookie by `@supabase/ssr`.
2. `/auth/callback` exchanges the code, then redirects to `next` only if it is a
   same-origin relative path (rejects `//`, `\`, schemes and encoded variants). Errors
   redirect to `/sign-in?error=…` with a generic message.
3. `src/proxy.ts` runs on every request: refreshes the session cookies, verifies the
   token with `getClaims()` (signature checked against the JWKS), sends unauthenticated
   requests for workspace routes to `/sign-in?next=…`, and sends signed-in users away from
   `/sign-in`. The `(app)` layout verifies again on the server. `getSession()` is never
   trusted on the server.
4. API calls (`src/lib/api/client.ts`) read the current access token from the browser
   client per request. A 401 triggers one refresh and retry, then a redirect to sign-in.
5. Sign-out and a change of user id (`onAuthStateChange`) clear the TanStack Query cache
   and delete the offline document cache (`clearOfflineDocuments()`).

Cookies: `SameSite=Lax`, `Path=/`, `Secure` when `NEXT_PUBLIC_SITE_URL` is https.
**They are not HttpOnly**: `@supabase/ssr` needs the browser client to read and refresh
them. Mitigations are the nonce-based CSP (`script-src 'self' 'nonce-…' 'strict-dynamic'`),
short token lifetime, and never placing tokens in `localStorage`, React props or HTML.

Environment: `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` (the
publishable key replaces the M1 `ANON_KEY` name), `NEXT_PUBLIC_SITE_URL`. No secret or
service-role key exists anywhere in the web app.

## API (apps/api)

`devasya_api.auth`:

- `jwks.py`: JWKS cache with TTL (`JWKS_CACHE_TTL_SECONDS`, default 600), fetch timeout,
  and one refresh on an unknown `kid` at most every 30 s (key rotation). The fetcher is
  injectable; tests serve generated ES256/RS256 keys without network.
- `verifier.py`: PyJWT verification with the asymmetric allow-list
  (`SUPABASE_JWT_ALGORITHMS`, default `ES256,RS256`). HS256 only if
  `SUPABASE_JWT_LEGACY_SECRET` is set. Checks signature, `iss`, `aud`, `exp`, `nbf`, `iat`,
  `sub` (canonical UUID), `role = authenticated`, `is_anonymous != true`.
- `dependencies.py`: `require_principal` reads `Authorization: Bearer`. Without
  `SUPABASE_URL` it fails closed with 401 `auth_not_configured`.
- `Principal`: `user_id`, `email`, `display_name`, `avatar_url` (display only), session
  id and selected verified claims. Membership is not cached on the principal; it is
  checked per request in the database.

Responses: 401 `unauthorized` (missing token), `invalid_token`, `token_expired`, each with
`WWW-Authenticate: Bearer`; 503 `auth_unavailable` when the JWKS cannot be fetched and no
cached key matches (still a rejection, but it tells clients the fault is server-side).
Tokens and claims other than the user id are never logged.

## Collaboration (apps/collab)

`src/jwt.ts` uses jose `createRemoteJWKSet` (10 min cache, 30 s cooldown, 5 s timeout)
and `jwtVerify` with the same rules. `onAuthenticate` verifies the token, then authorises
the document (see `collaboration.md`). Rejections close the socket with a generic
`permission-denied`.

## Testing

| Layer  | How                                                                                                                                                                                                                                                                                                                                            |
| ------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| API    | Unit tests with keys generated at test time: every rejection case, rotation, JWKS outage, HS256 on/off; integration tests over HTTP with signed tokens                                                                                                                                                                                         |
| Collab | Real WebSocket connections with generated ES256 keys and an in-process JWKS                                                                                                                                                                                                                                                                    |
| Web    | Vitest for redirect validation, route access, API client 401/403 handling, cache clearing                                                                                                                                                                                                                                                      |
| E2E    | **Simulated OAuth**: `apps/web/e2e/support/mock-auth-server.ts` implements the GoTrue endpoints the installed auth-js uses (authorize with an account chooser, PKCE token exchange, refresh, user, logout, JWKS) and signs ES256 tokens. API and collab verify those tokens through its JWKS exactly as in production. Google is not involved. |

No live Supabase project or Google OAuth client was available, so the real provider
round trip has **not** been tested. See "Provider setup" below.

## Provider setup (manual)

1. Supabase → Authentication → Sign In / Providers → Google: enable, paste the Google
   OAuth client id and secret (kept in Supabase, never in this repo).
2. Google Cloud console → OAuth client (Web): authorised redirect URI
   `https://<project-ref>.supabase.co/auth/v1/callback`.
3. Supabase → Authentication → URL Configuration: Site URL = `NEXT_PUBLIC_SITE_URL`;
   Redirect URLs include `${NEXT_PUBLIC_SITE_URL}/auth/callback` and, for development,
   `http://localhost:3000/auth/callback`.
4. Supabase → Project Settings → JWT signing keys: use asymmetric keys (ES256 or RS256) so
   the JWKS endpoint serves them. Only if the project still uses the legacy shared secret,
   set `SUPABASE_JWT_LEGACY_SECRET` on the API and collab servers (never in web).
5. Set `SUPABASE_URL` for the API and collab, and `NEXT_PUBLIC_SUPABASE_URL` /
   `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` for web. Disable anonymous sign-ins (they are
   rejected anyway).
