"use client";

import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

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
    // The pending badge changes from other screens (chat task cards, task pages).
    staleTime: 5_000,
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
      invalidateAfterDecision(queryClient, s);
    },
  });
}

/**
 * Everything a changeset decision can change, re-read from the server:
 * - changesets: this detail, the pending badge and the Review list (one prefix);
 * - agent runs: the run list and the run detail of this changeset's run (one prefix);
 * - pages: the tree, recent pages and every page detail, so titles and metadata of the
 *   affected pages refresh (editor text itself arrives live through the collaboration link);
 * - search results, which index page text.
 */
export function invalidateAfterDecision(
  queryClient: QueryClient,
  s: Pick<WorkspaceScope, "userId" | "workspaceId">,
): void {
  for (const queryKey of [
    queryKeys.changesets(s.userId, s.workspaceId),
    queryKeys.agentRuns(s.userId, s.workspaceId),
    queryKeys.pages(s.userId, s.workspaceId),
    queryKeys.searchAll(s.userId, s.workspaceId),
  ]) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

/**
 * Re-reads the changesets whenever `status` changes (a run starting or stopping to wait for
 * review), so the pending badge, the Review page and the landing list don't wait for a
 * reload or their stale time.
 */
export function useRefreshChangesetsOn(status: string | undefined): void {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  const userId = scope?.userId;
  const workspaceId = scope?.workspaceId;
  useEffect(() => {
    if (!userId || !workspaceId || status === undefined) return;
    void queryClient.invalidateQueries({ queryKey: queryKeys.changesets(userId, workspaceId) });
  }, [status, userId, workspaceId, queryClient]);
}
