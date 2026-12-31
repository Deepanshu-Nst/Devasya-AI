/**
 * Every key starts with ["user", userId, ...] so cached data can never be shown to a
 * different user, and a whole user's cache can be addressed by one prefix.
 */
export const queryKeys = {
  user: (userId: string) => ["user", userId] as const,
  bootstrap: (userId: string) => ["user", userId, "bootstrap"] as const,
  workspace: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId] as const,
  pages: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "pages"] as const,
  pageTrees: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "pages", "tree"] as const,
  pageTree: (userId: string, workspaceId: string, parentId: string | null) =>
    ["user", userId, "workspace", workspaceId, "pages", "tree", parentId ?? "root"] as const,
  pageDetail: (userId: string, workspaceId: string, pageId: string) =>
    ["user", userId, "workspace", workspaceId, "pages", "detail", pageId] as const,
  members: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "members"] as const,
  invitations: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "invitations"] as const,
  conversations: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "conversations"] as const,
  conversation: (userId: string, workspaceId: string, conversationId: string) =>
    ["user", userId, "workspace", workspaceId, "conversations", "detail", conversationId] as const,
  /** Prefix of every search result (search page and palette). */
  searchAll: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "search"] as const,
  search: (userId: string, workspaceId: string, mode: string, query: string) =>
    ["user", userId, "workspace", workspaceId, "search", mode, query] as const,
  voiceConfig: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "voice", "config"] as const,
  evaluation: (userId: string) => ["user", userId, "evaluation"] as const,
  agentRuns: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "agent-runs"] as const,
  agentRun: (userId: string, workspaceId: string, runId: string) =>
    ["user", userId, "workspace", workspaceId, "agent-runs", "detail", runId] as const,
  changesets: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "changesets"] as const,
  changeset: (userId: string, workspaceId: string, changesetId: string) =>
    ["user", userId, "workspace", workspaceId, "changesets", "detail", changesetId] as const,
  mcpTokens: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "mcp", "tokens"] as const,
  mcpConnections: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "mcp", "connections"] as const,
  mcpInvocations: (userId: string, workspaceId: string, connectionId: string) =>
    ["user", userId, "workspace", workspaceId, "mcp", "invocations", connectionId] as const,
  graph: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "graph"] as const,
  responsibleAi: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "responsible-ai"] as const,
  capabilities: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "capabilities"] as const,
  recentPagesAll: (userId: string, workspaceId: string) =>
    ["user", userId, "workspace", workspaceId, "pages", "recent"] as const,
  recentPages: (userId: string, workspaceId: string, origin: string) =>
    ["user", userId, "workspace", workspaceId, "pages", "recent", origin] as const,
};
