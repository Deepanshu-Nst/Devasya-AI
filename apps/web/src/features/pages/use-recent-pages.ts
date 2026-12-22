"use client";

import { useQuery } from "@tanstack/react-query";

import { listRecentPages } from "@/lib/api/endpoints";
import type { PageOrigin } from "@/lib/api/schemas";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope } from "../workspace/use-workspace";

/** GET /pages/recent for the selected workspace, optionally filtered by origin. */
export function useRecentPages(origin?: PageOrigin, limit = 20) {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? [...queryKeys.recentPages(scope.userId, scope.workspaceId, origin ?? "all"), limit]
      : ["user", "pending", "pages", "recent", origin ?? "all"],
    queryFn: ({ signal }) => {
      if (!scope) throw new Error("No workspace selected");
      return listRecentPages(scope.workspaceId, origin ? { origin, limit } : { limit }, signal);
    },
    enabled: scope !== null,
    staleTime: 5_000,
  });
}
