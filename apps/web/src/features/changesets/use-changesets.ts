"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  approveChangeset,
  getChangeset,
  listChangesets,
  rejectChangeset,
  undoChangeset,
} from "@/lib/api/changesets";
import type { ChangesetDetail } from "@/lib/api/changesets-schemas";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope, type WorkspaceScope } from "../workspace/use-workspace";

function requireScope(scope: WorkspaceScope | null): WorkspaceScope {
  if (!scope) throw new Error("No workspace selected");
  return scope;
}

export function useChangeset(changesetId: string) {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? queryKeys.changeset(scope.userId, scope.workspaceId, changesetId)
      : ["user", "pending", "changeset", changesetId],
    queryFn: ({ signal }) => getChangeset(requireScope(scope).workspaceId, changesetId, signal),
    enabled: scope !== null,
  });
}

export function useChangesetList(status?: "awaiting_approval") {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? [...queryKeys.changesets(scope.userId, scope.workspaceId), "list", status ?? "all"]
      : ["user", "pending", "changesets"],
    queryFn: ({ signal }) =>
      listChangesets(requireScope(scope).workspaceId, status ? { status } : {}, signal),
    enabled: scope !== null,
  });
}

export type Decision = "approve" | "reject" | "undo";

/**
 * Runs one decision. Cached changesets are replaced by the server's response; nothing is
 * updated optimistically, so the UI never shows a state the server did not return.
 */
export function useDecideChangeset(changesetId: string) {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (decision: Decision): Promise<ChangesetDetail> => {
      const { workspaceId } = requireScope(scope);
      if (decision === "approve") return approveChangeset(workspaceId, changesetId);
      if (decision === "reject") return rejectChangeset(workspaceId, changesetId);
      const result = await undoChangeset(workspaceId, changesetId);
      const s = requireScope(scope);
      queryClient.setQueryData(
        queryKeys.changeset(s.userId, s.workspaceId, result.revert.id),
        result.revert,
      );
      return result.original;
    },
    onSuccess: (detail) => {
      const s = requireScope(scope);
      queryClient.setQueryData(queryKeys.changeset(s.userId, s.workspaceId, changesetId), detail);
    },
    onSettled: () => {
      const s = requireScope(scope);
      // Lists, run details and (after undo) the stale detail are re-read from the server.
      void queryClient.invalidateQueries({
        queryKey: queryKeys.changesets(s.userId, s.workspaceId),
      });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.agentRuns(s.userId, s.workspaceId),
      });
    },
  });
}
