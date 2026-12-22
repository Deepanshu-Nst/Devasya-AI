# 0008: MCP integration

Status: accepted (M4)

## Context

Devasya must expose workspace tools to external MCP clients and let agents use tools from
external MCP servers, without a new service and without widening what an AI can change.

## Decisions

1. **Official SDKs only.** The Python `mcp` 2.3 server and client implement the protocol and
   Streamable HTTP; interop is tested against the TypeScript SDK in both directions.
2. **Served by the API process**, as a route with its own bearer auth. Not a microservice.
3. **Stateless HTTP, JSON responses.** Per-request authentication, no sessions to hijack, no
   sticky routing. Server-initiated requests (sampling, elicitation) are not offered.
4. **Personal, workspace-scoped, hashed tokens** resolved by a SECURITY DEFINER function, with
   `read` and `propose` scopes. The role is read on every call. Supabase JWTs are not accepted.
5. **One tool implementation.** The MCP server calls `ToolRegistry`, so scope, role, validation,
   timeouts and audit are identical to agents. Write tools only create pending changesets.
6. **Errors are results without `structuredContent`**, because the TypeScript SDK validates
   `structuredContent` against `outputSchema` even for errors (found by the interop test).
7. **External servers are untrusted.** SSRF guard with address pinning, no redirects, size and
   time caps; tools start disabled; any schema or description change disables them again;
   arguments validated before sending; results wrapped as untrusted data; credentials
   encrypted with rotating Fernet keys.
8. **External writes go through changesets** and run once after approval, never retried.
9. **External tools are agent-only** and are not re-exported by the Devasya MCP server.
10. `MCP_ALLOWED_HOSTS` was added to configure DNS-rebinding protection behind a proxy.

## Consequences

- A schema change on an external server needs the owner to re-enable the tool: safer, a bit
  more work.
- Using pinned IPs means a server that changes address is re-resolved on every operation, not
  mid-operation.
- The `httpx2` transport hook replaces the pool created by `AsyncHTTPTransport` (no public
  network-backend parameter); tests fail if the SDK stops honouring it.
- Stdio MCP servers are not supported for user-supplied servers (arbitrary command execution).
