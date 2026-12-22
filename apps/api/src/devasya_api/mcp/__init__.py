"""Model Context Protocol: the Devasya MCP server and the client for external servers.

* ``server``: Streamable HTTP endpoint (official SDK) exposing registry tools to bearer-token
  clients (docs/architecture/mcp-server.md).
* ``tokens``: personal access tokens for that endpoint.
* ``ssrf``, ``crypto``, ``client``, ``connections``, ``external``: connecting to external MCP
  servers and exposing their approved tools to agents (docs/architecture/mcp-client.md).
"""
