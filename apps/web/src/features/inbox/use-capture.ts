"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";

import { createCapture, type CaptureInput } from "@/lib/api/captures";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope } from "../workspace/use-workspace";

/** POST /captures. On success the page tree and recent-page lists are re-read. */
export function useCapture() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: CaptureInput) => {
      if (!scope) throw new Error("No workspace selected");
      return createCapture(scope.workspaceId, input);
    },
    onSuccess: () => {
      if (!scope) return;
      void queryClient.invalidateQueries({
        queryKey: queryKeys.pages(scope.userId, scope.workspaceId),
      });
    },
  });
}
