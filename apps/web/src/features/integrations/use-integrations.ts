"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  createMcpConnection,
  createMcpToken,
  deleteMcpConnection,
  listMcpConnections,
  listMcpInvocations,
  listMcpTokens,
  revokeMcpToken,
  setMcpConnectionEnabled,
  setMcpToolPermission,
  testMcpConnection,
} from "@/lib/api/mcp";
import type { McpConnectionInput, McpScope, ToolPermission } from "@/lib/api/mcp-schemas";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope, type WorkspaceScope } from "../workspace/use-workspace";

function requireScope(scope: WorkspaceScope | null): WorkspaceScope {
  if (!scope) throw new Error("No workspace selected");
  return scope;
}

export function useMcpTokens() {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? queryKeys.mcpTokens(scope.userId, scope.workspaceId)
      : ["user", "pending", "mcp-tokens"],
    queryFn: ({ signal }) => listMcpTokens(requireScope(scope).workspaceId, signal),
    enabled: scope !== null,
  });
}

export function useCreateMcpToken() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { name: string; scopes: McpScope[]; expiresInDays: number | null }) =>
      createMcpToken(requireScope(scope).workspaceId, input),
    onSuccess: () => {
      const s = requireScope(scope);
      void queryClient.invalidateQueries({
        queryKey: queryKeys.mcpTokens(s.userId, s.workspaceId),
      });
    },
  });
}

export function useRevokeMcpToken() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (tokenId: string) => revokeMcpToken(requireScope(scope).workspaceId, tokenId),
    onSettled: () => {
      const s = requireScope(scope);
      void queryClient.invalidateQueries({
        queryKey: queryKeys.mcpTokens(s.userId, s.workspaceId),
      });
    },
  });
}

export function useMcpConnections() {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? queryKeys.mcpConnections(scope.userId, scope.workspaceId)
      : ["user", "pending", "mcp-connections"],
    queryFn: ({ signal }) => listMcpConnections(requireScope(scope).workspaceId, signal),
    enabled: scope !== null,
  });
}

function useRefreshConnections() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return () => {
    const s = requireScope(scope);
    return queryClient.invalidateQueries({
      queryKey: queryKeys.mcpConnections(s.userId, s.workspaceId),
    });
  };
}

export function useCreateConnection() {
  const scope = useWorkspaceScope();
  const refresh = useRefreshConnections();
  return useMutation({
    mutationFn: (input: McpConnectionInput) =>
      createMcpConnection(requireScope(scope).workspaceId, input),
    onSuccess: () => refresh(),
  });
}

export function useTestConnection() {
  const scope = useWorkspaceScope();
  const refresh = useRefreshConnections();
  return useMutation({
    mutationFn: (connectionId: string) =>
      testMcpConnection(requireScope(scope).workspaceId, connectionId),
    onSettled: () => refresh(),
  });
}

export function useSetConnectionEnabled() {
  const scope = useWorkspaceScope();
  const refresh = useRefreshConnections();
  return useMutation({
    mutationFn: (input: { connectionId: string; enabled: boolean }) =>
      setMcpConnectionEnabled(requireScope(scope).workspaceId, input.connectionId, input.enabled),
    onSettled: () => refresh(),
  });
}

export function useDeleteConnection() {
  const scope = useWorkspaceScope();
  const refresh = useRefreshConnections();
  return useMutation({
    mutationFn: (connectionId: string) =>
      deleteMcpConnection(requireScope(scope).workspaceId, connectionId),
    onSettled: () => refresh(),
  });
}

export function useSetToolPermission() {
  const scope = useWorkspaceScope();
  const refresh = useRefreshConnections();
  return useMutation({
    mutationFn: (input: { connectionId: string; toolId: string; permission: ToolPermission }) =>
      setMcpToolPermission(
        requireScope(scope).workspaceId,
        input.connectionId,
        input.toolId,
        input.permission,
      ),
    onSettled: () => refresh(),
  });
}

export function useMcpInvocations(connectionId: string, enabled: boolean) {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? queryKeys.mcpInvocations(scope.userId, scope.workspaceId, connectionId)
      : ["user", "pending", "mcp-invocations"],
    queryFn: ({ signal }) =>
      listMcpInvocations(requireScope(scope).workspaceId, connectionId, signal),
    enabled: scope !== null && enabled,
  });
}
