"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { createCapture, uploadCaptureFile, type CaptureInput } from "@/lib/api/captures";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope } from "../workspace/use-workspace";

/** The page tree, recent pages and search results are re-read after a new page is saved. */
function useInvalidateCapturedPages() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useCallback(() => {
    if (!scope) return;
    // The pages prefix covers the tree (children), recent pages and page details.
    void queryClient.invalidateQueries({
      queryKey: queryKeys.pages(scope.userId, scope.workspaceId),
    });
    void queryClient.invalidateQueries({
      queryKey: queryKeys.searchAll(scope.userId, scope.workspaceId),
    });
  }, [queryClient, scope]);
}

/** POST /captures. On success the page tree, recent pages and search results are re-read. */
export function useCapture() {
  const scope = useWorkspaceScope();
  const onSuccess = useInvalidateCapturedPages();
  return useMutation({
    mutationFn: (input: CaptureInput) => {
      if (!scope) throw new Error("No workspace selected");
      return createCapture(scope.workspaceId, input);
    },
    onSuccess,
  });
}

/** POST /captures/upload (PDF, Word, CSV, HTML...). Same cache refresh as useCapture. */
export function useUploadCapture() {
  const scope = useWorkspaceScope();
  const onSuccess = useInvalidateCapturedPages();
  return useMutation({
    mutationFn: (file: File) => {
      if (!scope) throw new Error("No workspace selected");
      return uploadCaptureFile(scope.workspaceId, file);
    },
    onSuccess,
  });
}
