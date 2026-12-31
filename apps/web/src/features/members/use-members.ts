"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  createInvitation,
  listInvitations,
  listMembers,
  removeMember,
  revokeInvitation,
  updateMemberRole,
} from "@/lib/api/members";
import type { AssignableRole } from "@/lib/api/members-schemas";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope, type WorkspaceScope } from "../workspace/use-workspace";

function requireScope(scope: WorkspaceScope | null): WorkspaceScope {
  if (!scope) throw new Error("No workspace selected");
  return scope;
}

export function useMembers() {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? queryKeys.members(scope.userId, scope.workspaceId)
      : ["user", "pending", "members"],
    queryFn: ({ signal }) => listMembers(requireScope(scope).workspaceId, signal),
    enabled: scope !== null,
  });
}

/** Owners only: the API rejects everyone else. */
export function useInvitations(enabled: boolean) {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? queryKeys.invitations(scope.userId, scope.workspaceId)
      : ["user", "pending", "invitations"],
    queryFn: ({ signal }) => listInvitations(requireScope(scope).workspaceId, signal),
    enabled: scope !== null && enabled,
  });
}

function useRefresh() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return (which: "members" | "invitations") => {
    const s = requireScope(scope);
    const key =
      which === "members"
        ? queryKeys.members(s.userId, s.workspaceId)
        : queryKeys.invitations(s.userId, s.workspaceId);
    return queryClient.invalidateQueries({ queryKey: key });
  };
}

export function useUpdateMemberRole() {
  const scope = useWorkspaceScope();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (input: { userId: string; role: AssignableRole }) =>
      updateMemberRole(requireScope(scope).workspaceId, input.userId, input.role),
    // Refresh on failure too: a 404/409 means the list on screen is stale.
    onSettled: () => refresh("members"),
  });
}

export function useRemoveMember() {
  const scope = useWorkspaceScope();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (userId: string) => removeMember(requireScope(scope).workspaceId, userId),
    onSettled: () => refresh("members"),
  });
}

export function useCreateInvitation() {
  const scope = useWorkspaceScope();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (input: { email: string; role: AssignableRole }) =>
      createInvitation(requireScope(scope).workspaceId, input),
    onSuccess: () => refresh("invitations"),
  });
}

export function useRevokeInvitation() {
  const scope = useWorkspaceScope();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (invitationId: string) =>
      revokeInvitation(requireScope(scope).workspaceId, invitationId),
    onSettled: () => refresh("invitations"),
  });
}
