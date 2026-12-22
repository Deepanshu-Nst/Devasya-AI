"use client";

import { useQuery } from "@tanstack/react-query";

import {
  getRaiOverview,
  listRaiEvaluations,
  listRaiModels,
  listSecurityEvents,
} from "@/lib/api/responsible-ai";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope, type WorkspaceScope } from "../workspace/use-workspace";

function requireScope(scope: WorkspaceScope | null): WorkspaceScope {
  if (!scope) throw new Error("No workspace selected");
  return scope;
}

/** Owners only; for everyone else nothing is requested (the API would answer 404). */
function useRaiQuery<T>(
  part: string,
  extra: string | null,
  fn: (workspaceId: string, signal: AbortSignal) => Promise<T>,
) {
  const scope = useWorkspaceScope();
  const owner = scope?.role === "owner";
  return useQuery({
    queryKey: scope
      ? [...queryKeys.responsibleAi(scope.userId, scope.workspaceId), part, extra]
      : ["user", "pending", "responsible-ai", part, extra],
    queryFn: ({ signal }) => fn(requireScope(scope).workspaceId, signal),
    enabled: owner,
    // 404 means "not available": retrying cannot change that.
    retry: false,
  });
}

export const useRaiOverview = () => useRaiQuery("overview", null, getRaiOverview);
export const useSecurityEvents = (category: string | null) =>
  useRaiQuery("security-events", category, (workspaceId, signal) =>
    listSecurityEvents(workspaceId, { category, limit: 50 }, signal),
  );
export const useRaiModels = () => useRaiQuery("models", null, listRaiModels);
export const useRaiEvaluations = () => useRaiQuery("evaluations", null, listRaiEvaluations);
