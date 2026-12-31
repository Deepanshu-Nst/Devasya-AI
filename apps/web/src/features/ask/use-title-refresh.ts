"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef } from "react";

import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope } from "../workspace/use-workspace";

/**
 * After the first answer of a conversation the server writes a short title in the
 * background (at most a few seconds later). Re-reading the conversations then shows it in
 * the list and the header without a reload.
 */
export const TITLE_REFRESH_DELAYS_MS = [1_500, 5_000] as const;

/** Returns `schedule(conversationId)`; pending refreshes are dropped on unmount. */
export function useTitleRefresh() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>());

  useEffect(() => {
    const pending = timers.current;
    return () => {
      for (const timer of pending) clearTimeout(timer);
      pending.clear();
    };
  }, []);

  return useCallback(
    (conversationId: string) => {
      if (!scope) return;
      const { userId, workspaceId } = scope;
      for (const delay of TITLE_REFRESH_DELAYS_MS) {
        const timer = setTimeout(() => {
          timers.current.delete(timer);
          void queryClient.invalidateQueries({
            queryKey: [...queryKeys.conversations(userId, workspaceId), "list"],
          });
          void queryClient.invalidateQueries({
            queryKey: queryKeys.conversation(userId, workspaceId, conversationId),
          });
        }, delay);
        timers.current.add(timer);
      }
    },
    [queryClient, scope],
  );
}
