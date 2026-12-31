"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { deleteConversation, getConversation, listConversations } from "@/lib/api/ask";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope } from "../workspace/use-workspace";

export function useConversationList() {
  const scope = useWorkspaceScope();
  return useInfiniteQuery({
    queryKey: scope
      ? [...queryKeys.conversations(scope.userId, scope.workspaceId), "list"]
      : ["user", "pending", "conversations"],
    queryFn: ({ pageParam, signal }) => {
      if (!scope) throw new Error("No workspace selected");
      return listConversations(scope.workspaceId, pageParam, signal);
    },
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: scope !== null,
    // Chat actions and voice turns change the list from other screens.
    staleTime: 5_000,
  });
}

export function useConversation(conversationId: string | null) {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey:
      scope && conversationId
        ? queryKeys.conversation(scope.userId, scope.workspaceId, conversationId)
        : ["user", "pending", "conversation"],
    queryFn: ({ signal }) => {
      if (!scope || !conversationId) throw new Error("No conversation");
      return getConversation(scope.workspaceId, conversationId, signal);
    },
    enabled: scope !== null && conversationId !== null,
    retry: false,
  });
}

export function useDeleteConversation() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (conversationId: string) => {
      if (!scope) throw new Error("No workspace selected");
      return deleteConversation(scope.workspaceId, conversationId);
    },
    onSettled: () => {
      if (!scope) return;
      return queryClient.invalidateQueries({
        queryKey: queryKeys.conversations(scope.userId, scope.workspaceId),
      });
    },
  });
}
