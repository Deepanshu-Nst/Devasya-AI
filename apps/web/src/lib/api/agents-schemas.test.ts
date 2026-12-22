import { describe, expect, it } from "vitest";

import {
  agentRunDetailSchema,
  agentRunSchema,
  agentSseDataSchema,
  isTerminalStatus,
} from "./agents-schemas";
import { changesetDetailSchema, undoResponseSchema } from "./changesets-schemas";
import {
  mcpConnectionSchema,
  mcpInvocationSchema,
  mcpTestResultSchema,
  mcpTokenCreatedSchema,
} from "./mcp-schemas";

const ID = "11111111-1111-4111-8111-111111111111";
const NOW = "2026-01-01T00:00:00Z";

// Shapes follow apps/api/src/devasya_api/domain/{agents,changesets,mcp}.py.
const run = {
  id: ID,
  workspace_id: ID,
  conversation_id: null,
  source: "web",
  request: "do it",
  status: "waiting_approval",
  current_step: "approval",
  plan: [{ index: 0, title: "Read", tool: "get_page", status: "done" }],
  summary: null,
  result: {
    citations: [
      {
        ref: "S1",
        ordinal: 1,
        page_id: ID,
        block_id: null,
        source_block_id: "b1",
        source_revision: null,
        page_title: "Roadmap",
        heading_path: [],
        excerpt: "text",
        route: `/pages/${ID}`,
        available: true,
      },
    ],
    changeset_ids: [ID],
    answer: null,
  },
  usage: {
    steps: 1,
    tool_calls: 1,
    llm_calls: 2,
    prompt_tokens: 10,
    completion_tokens: 5,
    external_calls: 0,
  },
  limits: { max_steps: 8 },
  error_code: null,
  created_at: NOW,
  updated_at: NOW,
  started_at: NOW,
  completed_at: null,
};

const summary = {
  id: ID,
  workspace_id: ID,
  page_id: ID,
  page_title: "Roadmap",
  agent_run_id: ID,
  origin: "agent",
  operation_type: "edit_page",
  status: "awaiting_approval",
  summary: "Append items",
  error_code: null,
  reverts_changeset_id: null,
  reverted_by_changeset_id: null,
  created_at: NOW,
  approved_at: null,
  applied_at: null,
  reverted_at: null,
};

const detail = {
  ...summary,
  source_revision: 3,
  resulting_revision: null,
  operations: [{ op: "insert_blocks", position: { at: "end" }, blocks: [] }],
  preview: {
    page_title: "Roadmap",
    title_change: { from: "A", to: "B" },
    move: null,
    diff: [
      {
        kind: "added",
        before: null,
        after: { block_id: "x", type: "paragraph", text: "t", depth: 0, props: {} },
      },
    ],
    diff_truncated: false,
  },
  conflict: null,
  events: [{ event: "proposed", detail: {}, created_at: NOW }],
};

describe("agent schemas", () => {
  it("parses a run with a null citation revision", () => {
    const parsed = agentRunSchema.parse(run);
    expect(parsed.result.citations[0]?.source_revision).toBe(0);
    expect(parsed.plan[0]?.status).toBe("done");
  });

  it("parses run detail with embedded changesets and tool calls", () => {
    const parsed = agentRunDetailSchema.parse({
      run,
      events: [{ seq: 1, type: "status", payload: { status: "queued" }, created_at: NOW }],
      tool_calls: [
        {
          id: ID,
          tool_name: "get_page",
          origin: "agent",
          permission: "read",
          status: "ok",
          error_code: null,
          duration_ms: 12,
          changeset_id: null,
          created_at: NOW,
        },
      ],
      changesets: [summary],
    });
    expect(parsed.changesets[0]?.status).toBe("awaiting_approval");
  });

  it("rejects an unknown status", () => {
    expect(agentRunSchema.safeParse({ ...run, status: "exploding" }).success).toBe(false);
  });

  it("parses an SSE frame and knows terminal states", () => {
    expect(
      agentSseDataSchema.parse({ seq: 4, type: "tool.started", payload: { tool: "x" } }).seq,
    ).toBe(4);
    expect(isTerminalStatus("failed")).toBe(true);
    expect(isTerminalStatus("waiting_approval")).toBe(false);
  });
});

describe("changeset schemas", () => {
  it("parses detail, tolerating missing optional diff sides", () => {
    const parsed = changesetDetailSchema.parse(detail);
    expect(parsed.preview.title_change).toEqual({ from: "A", to: "B" });
    expect(parsed.preview.diff[0]?.before).toBeNull();
  });

  it("parses the undo response", () => {
    const parsed = undoResponseSchema.parse({
      revert: { ...detail, operation_type: "revert", status: "applied" },
      original: { ...detail, status: "reverted" },
    });
    expect(parsed.original.status).toBe("reverted");
  });
});

describe("mcp schemas", () => {
  const token = {
    id: ID,
    workspace_id: ID,
    name: "n",
    token_prefix: "dvs_mcp_ab",
    scopes: ["read"],
    expires_at: null,
    last_used_at: null,
    revoked_at: null,
    created_at: NOW,
  };
  const connection = {
    id: ID,
    workspace_id: ID,
    name: "docs",
    url: "https://x.test/mcp",
    transport: "streamable_http",
    auth_type: "bearer",
    auth_header_name: null,
    enabled: true,
    status: "connected",
    last_error_code: null,
    last_checked_at: NOW,
    server_info: { name: "x" },
    created_at: NOW,
    updated_at: NOW,
    tools: [
      {
        id: ID,
        connection_id: ID,
        name: "echo",
        title: null,
        description: "Echo",
        input_schema: {},
        output_schema: null,
        annotations: {},
        permission: "disabled",
        discovered_at: NOW,
        updated_at: NOW,
      },
    ],
  };

  it("parses created tokens with the one-time secret", () => {
    expect(mcpTokenCreatedSchema.parse({ token, secret: "dvs_mcp_x" }).secret).toBe("dvs_mcp_x");
  });

  it("parses connections and drops anything secret-like it does not know", () => {
    const parsed = mcpConnectionSchema.parse({ ...connection, secret: "leak", token: "leak" });
    expect(JSON.stringify(parsed)).not.toContain("leak");
    expect(parsed.tools[0]?.permission).toBe("disabled");
  });

  it("parses test results and invocations", () => {
    expect(mcpTestResultSchema.parse({ connection, ok: true, discovered: 1 }).discovered).toBe(1);
    expect(
      mcpInvocationSchema.parse({
        id: ID,
        tool_name: "echo",
        permission: "read_only",
        status: "ok",
        error_code: null,
        duration_ms: 4,
        user_id: ID,
        changeset_id: null,
        created_at: NOW,
        completed_at: NOW,
      }).tool_name,
    ).toBe("echo");
  });
});
