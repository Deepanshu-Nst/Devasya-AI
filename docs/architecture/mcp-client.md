# MCP client (external servers)

Contract: [m4-m5-integration-contract.md](m4-m5-integration-contract.md) section 6. Decision:
[0008-mcp-integration](../decisions/0008-mcp-integration.md). Code:
`apps/api/src/devasya_api/mcp/{ssrf,crypto,client,connections,external}.py`, routes
`api/v1/mcp_connections.py`.

Owners connect Devasya to external MCP servers. Members can list connections and tools (no
secrets). Everything runs as the caller under RLS (`mcp_connections`, `mcp_tools`,
`mcp_connection_secrets` policies: members read, owners write).

## Lifecycle

1. `POST .../mcp/connections` `{name, url, auth}`; `name` is a slug (`[A-Za-z0-9_.-]{1,40}`)
   because tools are named `mcp:{name}:{tool}`. `auth` is `none`, `bearer` or `header`
   (header names that would break the protocol, such as `Host` or `Cookie`, are refused).
2. `POST .../{id}/test` connects (SDK `Client`, auto-negotiation), initializes, lists tools
   (paged, at most `MCP_CLIENT_MAX_TOOLS`) and stores them. The database transaction is not
   held open during network I/O.
3. New tools are stored `disabled`. The owner sets `PATCH .../tools/{tool_id}`
   `{permission: disabled | read_only | approval_required}`.
4. A re-test that finds a different `schema_hash` stores the new definition and sets the tool
   back to `disabled` (`changed_tools` in the response). The hash covers name, title,
   description, input and output schema and annotations, so a changed description counts.
   Tools that disappeared are deleted; tools with invalid names, schemas or sizes are skipped.
5. Changing the URL deletes all stored tools (permissions never carry over to another server).

Stored data is bounded: description 2000 characters, title 200, schemas 32 KiB, control
characters removed. Descriptions are data, shown to users and the model as untrusted text.

## Credentials

Fernet via `MCP_ENCRYPTION_KEYS` (comma separated, newest first, `MultiFernet`): the first key
encrypts, all decrypt, so rotation needs no re-entry. `mcp_connection_secrets` holds
ciphertext, `key_id` (`k` + 12 hex of SHA-256 of the key) and, for `header` auth, the header
name. Plaintext exists only in memory while a connection is opened. Without keys,
authenticated connections answer `503 encryption_not_configured`; unauthenticated ones work.
Responses, logs, audit rows and error messages never contain credentials (tests check the
database, API responses, `caplog` and `tool_invocations`).

## SSRF guard (`ssrf.py`)

1. URL syntax: https only (`http` when `MCP_CLIENT_ALLOW_HTTP`, development/test only); no
   user info, query or fragment; at most 2048 ASCII characters (IDNs as punycode); decimal,
   octal, hex and short IPv4 forms are decoded; numeric last labels are rejected; metadata
   names (`metadata.google.internal`, ...), `localhost`, `*.internal`, `*.local`, single-label
   names are blocked before DNS.
2. DNS: every returned address must be public: loopback, private, link-local (including
   169.254.169.254), CGNAT 100.64/10, multicast, reserved, documentation, unspecified, IPv6
   ULA/link-local, and IPv4-mapped, NAT64, 6to4 and IPv4-compatible forms of those.
3. Allow-list: `MCP_CLIENT_ALLOWED_PRIVATE_HOSTS` entries (`host:port`) skip the address check,
   honoured only when `APP_ENV` is development or test.
4. Pinning: `PinnedTransport` (an httpx2 transport over an httpcore2 pool with a network
   backend) always dials the address validated in step 2. TLS still verifies the certificate
   against the URL host. No second DNS lookup exists, so rebinding cannot change the address.
   Requests for any other origin, proxies and environment settings are refused or ignored.
5. Redirects: any 3xx is an error (`redirect_blocked`). Response bodies above
   `max(1 MiB, 4 x MCP_CLIENT_MAX_RESULT_BYTES)` abort (`response_too_large`). Timeouts:
   `MCP_CLIENT_TIMEOUT_SECONDS` per operation, total 2x (calls) or 3x (discovery).

The check runs on create, on URL change, and again before every connection.

## Calling tools (`external.py`)

- `load_external_bundles` + `build_external_tools(bundles, settings) -> list[ToolSpec]` give
  registry specs named `mcp:{connection}:{tool}`. `read_only` -> `external_read`;
  `approval_required` -> `external_write` with `requires_approval`, editor role, not idempotent.
  Origins are `{"agent"}` only: Devasya never re-exports an external server through its own MCP
  endpoint. Disabled tools and disabled connections are not registered.
- `invoke_external_tool(ctx, connection, tool, arguments)`: re-reads connection and tool as
  the caller; refuses disabled/changed tools; validates arguments with `jsonschema`
  Draft 2020-12 against the stored schema **before anything is sent** (remote `$ref` is never
  fetched); connects through the guard; checks result size (`MCP_CLIENT_MAX_RESULT_BYTES`),
  `outputSchema`; returns `ExternalToolOutput` with `untrusted: true`, the text, structured
  content and a notice. Remote `isError` results are returned as data with `is_error`.
  It writes a `tool_invocations` row with `origin="mcp_client"` and `mcp_connection_id`
  (shape and size only). When called through the registry the agent's own row exists as well.
- `external_write` tools only propose: `propose_external_call` stores an
  `external_tool_call` changeset with `operations=[{tool: "mcp:conn:tool", arguments}]`. A
  `ctx.services["external_call_proposer"]` overrides it.
- `ExternalToolRunner` is installed as `app.state.external_tool_executor` and called by
  `ChangesetService` on approval. It makes exactly one attempt through
  `execute_approved_external_call` (editor role, enabled connection, tool still
  `approval_required`, arguments re-validated) and raises on failure. There is no retry;
  a timeout leaves the remote effect unknown.

## Error codes

`url_not_allowed`, `dns_failed`, `connect_failed`, `timeout`, `auth_failed`,
`server_disconnected`, `protocol_error`, `redirect_blocked`, `response_too_large`,
`result_too_large`, `invalid_arguments`, `invalid_tool_output`, `tool_disabled`,
`tool_changed`, `connection_disabled`, `encryption_not_configured`, `credentials_unreadable`,
`remote_rate_limited`. Remote error text is never passed on.

## Tests

`make test-mcp`: a real SDK server in a subprocess on 127.0.0.1
(`tests/mcp_support/external_server.py`, with hostile tools) and a TypeScript SDK server
(`apps/web/e2e/support/mcp-server.ts`). Unit tests cover the SSRF matrix with real sockets for
pinning, redirects and caps.
