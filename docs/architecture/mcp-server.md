# Devasya MCP server

Contract: [m4-m5-integration-contract.md](m4-m5-integration-contract.md) section 5. Decision:
[0008-mcp-integration](../decisions/0008-mcp-integration.md).

External MCP clients (Claude Desktop, IDEs, the TypeScript or Python SDK) use a workspace's
tools through the API process. Code: `apps/api/src/devasya_api/mcp/{server,tokens}.py`,
routes `api/v1/mcp_tokens.py`.

## Transport

- Official Python SDK (`mcp` 2.3): low-level `Server` plus `StreamableHTTPSessionManager`.
  No JSON-RPC or transport code is ours.
- Mounted as a Starlette route at `MCP_SERVER_PATH` (default `/mcp`) in the FastAPI app. The
  session manager's task group runs in its own task inside the app lifespan
  (`McpServerRuntime.run`), so repeated start/stop in one process is safe.
- **Stateless HTTP with JSON responses.** Every request is authenticated on its own; there is
  no server-side session to hijack or expire, and nothing to share between API replicas.
- Protocol versions come from the SDK (`mcp_types.version`): handshake versions up to
  `2025-11-25` through `initialize`, and `2026-07-28` through `server/discover`. Observed in
  the interop tests: the Python SDK client negotiates `2026-07-28`, the TypeScript SDK 1.32.3
  client `2025-11-25`.
- Request bodies are capped at 1 MiB.
- DNS-rebinding protection uses the SDK's `TransportSecuritySettings`: the `Host` header must
  be an allowed host (421 otherwise) and a present `Origin` must be allowed (403). In
  development/test loopback names are allowed; add the public API host with
  `MCP_ALLOWED_HOSTS` (comma separated) behind a reverse proxy. Origins come from
  `WEB_APP_URL` and `CORS_ALLOWED_ORIGINS`.

## Authentication

`Authorization: Bearer dvs_mcp_<40 alphanumerics>`. `app_security.resolve_mcp_token(sha256(token))`
(SECURITY DEFINER) returns `{token_id, user_id, workspace_id, scopes, role}` only for an
unrevoked, unexpired token whose owner is still a member, and records `last_used_at`.

Missing, malformed, unknown, revoked, expired and removed-member tokens are indistinguishable:
`401` with `WWW-Authenticate: Bearer realm="devasya-mcp"` (plus `error="invalid_token"` when a
token was presented). Supabase JWTs are never accepted. A database outage answers `503`; the
rate limiter fails closed (`503`).

Per-token fixed-window rate limit in Redis (`MCP_RATE_LIMIT_PER_MINUTE`): `429` with
`Retry-After`.

The verified identity is stored in the ASGI scope and read by the handlers. It becomes
`ToolContext(origin="mcp_server", user_id, workspace_id, mcp_token_id, scopes)`; a token can
only ever act in its own workspace and as its own user. There is no workspace argument, and
tool inputs reject unknown fields.

## Tools

- `tools/list` = `ToolRegistry.available("mcp_server", role, scopes)`. `read` scope: read
  tools. `propose` scope: also the write tools. Agent-only tools never appear. A member demoted
  after token creation loses the write tools immediately (role is read per request).
- `tools/call` = `ToolRegistry.invoke`: validates input, checks origin, scope and the
  member's current role, enforces the timeout, validates output, writes a `tool_invocations`
  row (`origin="mcp_server"`, `mcp_token_id`; argument summaries only).
- Success: `structuredContent` (the output model) and a short text rendering. Write tools
  return a pending `ChangesetRef`; the text says nothing was changed.
- Failure: `isError: true`, text `"{code}: {message}"` and `_meta["devasya/error"] =
{code, retryable}`. `structuredContent` is omitted on purpose: the TypeScript SDK validates it
  against the tool's `outputSchema` even for errors.
- Tool services (retrieval, LLM, document client) come from
  `tools.services.build_tool_services(app.state)`, built once per app.

## Logging and audit

Connection lifecycle: `mcp connection opened` (token id, workspace id, method, protocol
version), rejections (reason class), rate limiting (token id). Never the token, arguments or
results. Audit rows are written by the registry.

## Token API (`/api/v1`, Supabase bearer, own tokens only)

- `POST /workspaces/{ws}/mcp/tokens` `{name, scopes: ["read"] | ["read","propose"],
expires_in_days?}` -> `201 {token, secret}`. `Cache-Control: no-store`. The secret is
  returned once; the database stores `sha256` and a 12-character display prefix and the API
  role cannot read the hash column. Default lifetime `MCP_TOKEN_TTL_DAYS`. Viewers can only
  mint `read` tokens. At most 25 active tokens per user and workspace.
- `GET /workspaces/{ws}/mcp/tokens`, `DELETE /workspaces/{ws}/mcp/tokens/{id}` (revoke,
  idempotent). Nobody sees another user's tokens, including workspace owners.

## Connecting

`make dev-mcp` prints the steps. Python: `Client(streamable_http_client(url, http_client=
httpx2.AsyncClient(headers={"Authorization": "Bearer ..."})))`. TypeScript:
`new StreamableHTTPClientTransport(new URL(url), {requestInit: {headers}})`.

## Tests

`make test-mcp`: Python SDK client and TypeScript SDK client (`apps/web/e2e/support/mcp-client.ts`)
against uvicorn on a free port with Postgres and Redis; read/write scopes, role changes,
revocation, expiry, removed members, Host/Origin, body size, rate limit, secrecy in logs.
The write tool in these tests is a labelled fake; W2's tools are covered by their own tests.
