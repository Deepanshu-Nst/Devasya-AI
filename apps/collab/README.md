# @devasya/collab

Real-time collaboration service (Hocuspocus 4.11 + Yjs). **M1 status: service boundary only.**
Every WebSocket connection is rejected (fail closed). Authentication and persistence arrive in M2.

## Endpoints

| Endpoint                        | Behaviour                                                                 |
| ------------------------------- | ------------------------------------------------------------------------- |
| `GET /health`                   | `200 {"status":"ok","service":"devasya-collab","version":"<semver>"}`     |
| any other HTTP path             | `404 {"error":"not_found"}`                                               |
| WebSocket (Hocuspocus protocol) | `onAuthenticate` always throws in M1; clients receive `permission-denied` |

Default bind: `127.0.0.1:1234`.

## Configuration (environment)

| Variable           | Default       | Values                                                  |
| ------------------ | ------------- | ------------------------------------------------------- |
| `COLLAB_HOST`      | `127.0.0.1`   | bind address                                            |
| `COLLAB_PORT`      | `1234`        | 0-65535                                                 |
| `COLLAB_ENV`       | `development` | `development`, `test`, `staging`, `production`          |
| `LOG_LEVEL`        | `info`        | `debug`, `info`, `warn`, `error`                        |
| `COLLAB_AUTH_MODE` | `disabled`    | only `disabled` exists in M1 (rejects every connection) |

Invalid values stop the process at startup.

## Document names

`workspace:<workspaceId>:page:<pageId>`. Ids match `[A-Za-z0-9_-]{1,64}`. Names are validated
with zod in the auth step; invalid names are rejected, as are valid names in M1.

## Module layout

- `src/config.ts` zod-validated env
- `src/auth.ts` `TokenVerifier`, `authenticateConnection` (fail closed), document name parsing
- `src/persistence.ts` `DocumentStore`, `NotConfiguredDocumentStore`
- `src/health.ts` HTTP handler
- `src/server.ts` `createCollabServer(config, deps)`; `src/index.ts` entry with SIGTERM/SIGINT shutdown
- `src/logger.ts` JSON-lines logger

## Planned for M2

- `TokenVerifier` backed by Supabase JWT verification (signature, issuer, audience, expiry) plus a
  workspace membership check for the `workspaceId` in the document name.
- A Postgres-backed `DocumentStore`. Yjs state is persisted as native binary
  (`Y.encodeStateAsUpdate` / `Y.applyUpdate`), never reconstructed from JSON.

## Hocuspocus v4 notes

- `new Server({...})` creates the HTTP and WebSocket server; `listen()` starts it, `destroy()` stops it.
  `stopOnSignals` defaults to true; this service sets it false and handles signals itself.
- The `onRequest` hook runs for every HTTP request. After it resolves, Hocuspocus writes its own
  `200 "Welcome to Hocuspocus!"`. To answer custom routes, write the response and then reject
  with a falsy value (see `src/server.ts`).
- A throwing `onAuthenticate` sends a `permission-denied` auth message to the client.
  Hocuspocus logs the error to stderr through `console.error`.

## Scripts

`pnpm dev`, `pnpm build`, `pnpm start`, `pnpm lint`, `pnpm typecheck`, `pnpm test`.

## Docker

Build from the repo root: `docker build -f apps/collab/Dockerfile -t devasya-collab .`
The image runs as the non-root `node` user and exposes 1234.
