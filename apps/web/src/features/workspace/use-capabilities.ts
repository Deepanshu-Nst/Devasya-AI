"use client";

import { useQuery } from "@tanstack/react-query";

import { getCapabilities } from "@/lib/api/capabilities";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope } from "./use-workspace";

/** Server-reported availability of Ask, Delegate, Capture, Voice, semantic search and MCP. */
export function useCapabilities() {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? queryKeys.capabilities(scope.userId, scope.workspaceId)
      : ["user", "pending", "capabilities"],
    queryFn: ({ signal }) => {
      if (!scope) throw new Error("No workspace selected");
      return getCapabilities(scope.workspaceId, signal);
    },
    enabled: scope !== null,
    staleTime: 60_000,
  });
}
