import { api } from "./client";
import {
  mcpConnectionListSchema,
  mcpConnectionSchema,
  mcpInvocationListSchema,
  mcpTestResultSchema,
  mcpTokenCreatedSchema,
  mcpTokenListSchema,
  mcpToolSchema,
  type McpConnectionInput,
  type McpScope,
  type ToolPermission,
} from "./mcp-schemas";

const base = (workspaceId: string) => `/workspaces/${workspaceId}/mcp`;

export function listMcpTokens(workspaceId: string, signal?: AbortSignal) {
  return api.request({ path: `${base(workspaceId)}/tokens`, schema: mcpTokenListSchema, signal });
}

export function createMcpToken(
  workspaceId: string,
  input: { name: string; scopes: McpScope[]; expiresInDays: number | null },
) {
  return api.request({
    method: "POST",
    path: `${base(workspaceId)}/tokens`,
    body: {
      name: input.name,
      scopes: input.scopes,
      ...(input.expiresInDays ? { expires_in_days: input.expiresInDays } : {}),
    },
    schema: mcpTokenCreatedSchema,
  });
}

export function revokeMcpToken(workspaceId: string, tokenId: string): Promise<void> {
  return api.request({
    method: "DELETE",
    path: `${base(workspaceId)}/tokens/${tokenId}`,
    schema: null,
  });
}

export function listMcpConnections(workspaceId: string, signal?: AbortSignal) {
  return api.request({
    path: `${base(workspaceId)}/connections`,
    schema: mcpConnectionListSchema,
    signal,
  });
}

export function createMcpConnection(workspaceId: string, input: McpConnectionInput) {
  return api.request({
    method: "POST",
    path: `${base(workspaceId)}/connections`,
    body: input,
    schema: mcpConnectionSchema,
  });
}

export function setMcpConnectionEnabled(
  workspaceId: string,
  connectionId: string,
  enabled: boolean,
) {
  return api.request({
    method: "PATCH",
    path: `${base(workspaceId)}/connections/${connectionId}`,
    body: { enabled },
    schema: mcpConnectionSchema,
  });
}

export function deleteMcpConnection(workspaceId: string, connectionId: string): Promise<void> {
  return api.request({
    method: "DELETE",
    path: `${base(workspaceId)}/connections/${connectionId}`,
    schema: null,
  });
}

export function testMcpConnection(workspaceId: string, connectionId: string) {
  return api.request({
    method: "POST",
    path: `${base(workspaceId)}/connections/${connectionId}/test`,
    schema: mcpTestResultSchema,
  });
}

export function setMcpToolPermission(
  workspaceId: string,
  connectionId: string,
  toolId: string,
  permission: ToolPermission,
) {
  return api.request({
    method: "PATCH",
    path: `${base(workspaceId)}/connections/${connectionId}/tools/${toolId}`,
    body: { permission },
    schema: mcpToolSchema,
  });
}

export function listMcpInvocations(
  workspaceId: string,
  connectionId: string,
  signal?: AbortSignal,
) {
  return api.request({
    path: `${base(workspaceId)}/connections/${connectionId}/invocations`,
    query: { limit: 20 },
    schema: mcpInvocationListSchema,
    signal,
  });
}
