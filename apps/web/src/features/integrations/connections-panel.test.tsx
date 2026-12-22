import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { McpConnection } from "@/lib/api/mcp-schemas";

const ID = "11111111-1111-4111-8111-111111111111";
const NOW = "2026-01-01T00:00:00Z";

const connection: McpConnection = {
  id: ID,
  workspace_id: ID,
  name: "docs",
  url: "https://mcp.example.com/mcp",
  transport: "streamable_http",
  auth_type: "header",
  auth_header_name: "X-Api-Key",
  enabled: true,
  status: "connected",
  last_error_code: null,
  last_checked_at: NOW,
  server_info: {},
  created_at: NOW,
  updated_at: NOW,
  tools: [
    {
      id: ID,
      connection_id: ID,
      name: "search_docs",
      title: null,
      description: "Search the docs",
      permission: "approval_required",
      discovered_at: NOW,
      updated_at: NOW,
    },
  ],
};

const idle = { isPending: false, isError: false, mutate: vi.fn(), variables: undefined };

vi.mock("./use-integrations", () => ({
  useMcpConnections: () => ({ isPending: false, isError: false, data: [connection] }),
  useCreateConnection: () => idle,
  useDeleteConnection: () => idle,
  useTestConnection: () => idle,
  useSetConnectionEnabled: () => idle,
  useSetToolPermission: () => idle,
  useMcpInvocations: () => ({ isPending: false, isError: false, data: [] }),
}));

import { ConnectionsPanel } from "./connections-panel";

describe("ConnectionsPanel", () => {
  it("is read-only for non-owners: no add form, no actions, no permission selector", () => {
    render(<ConnectionsPanel canManage={false} />);
    expect(screen.getByTestId("connections-readonly")).toHaveTextContent("Only workspace owners");
    expect(screen.queryByRole("form", { name: "Add external MCP server" })).toBeNull();
    expect(screen.queryByTestId("connection-test")).toBeNull();
    expect(screen.queryByRole("button", { name: /Disconnect/ })).toBeNull();
    const tool = screen.getByTestId("mcp-tool");
    expect(within(tool).queryByRole("combobox")).toBeNull();
    expect(tool).toHaveTextContent("Approval required");
  });

  it("owners get the form, actions and the permission selector; credentials stay hidden", () => {
    render(<ConnectionsPanel canManage />);
    expect(screen.getByRole("form", { name: "Add external MCP server" })).toBeInTheDocument();
    expect(screen.getByTestId("connection-test")).toBeInTheDocument();
    expect(screen.getByLabelText("Permission for search_docs")).toHaveValue("approval_required");
    expect(screen.getByTestId("mcp-connection")).toHaveTextContent(
      "header X-Api-Key (value hidden)",
    );
  });
});
