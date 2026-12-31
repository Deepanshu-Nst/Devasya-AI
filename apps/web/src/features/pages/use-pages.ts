"use client";

import { useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";

import {
  archivePage,
  createPage,
  getPage,
  listPageChildren,
  updatePage,
} from "@/lib/api/endpoints";
import type { PageDetail, PageNode } from "@/lib/api/schemas";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope, type WorkspaceScope } from "../workspace/use-workspace";

function requireScope(scope: WorkspaceScope | null): WorkspaceScope {
  if (!scope) throw new Error("No workspace selected");
  return scope;
}

/** Children of one tree node (root when `parentId` is null). Fetched lazily via `enabled`. */
export function usePageChildren(parentId: string | null, enabled = true) {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? queryKeys.pageTree(scope.userId, scope.workspaceId, parentId)
      : ["user", "pending", "pages", "tree", parentId ?? "root"],
    queryFn: ({ signal }) => listPageChildren(requireScope(scope).workspaceId, parentId, signal),
    enabled: enabled && scope !== null,
    // Pages are created from the chat and by approved changes, not only here.
    staleTime: 5_000,
  });
}

export function usePage(pageId: string, enabled = true) {
  const scope = useWorkspaceScope();
  return useQuery({
    queryKey: scope
      ? queryKeys.pageDetail(scope.userId, scope.workspaceId, pageId)
      : ["user", "pending", "pages", "detail", pageId],
    queryFn: ({ signal }) => getPage(requireScope(scope).workspaceId, pageId, signal),
    enabled: enabled && scope !== null,
    retry: false,
  });
}

export function useCreatePage() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { parentId: string | null; title?: string }) =>
      createPage(requireScope(scope).workspaceId, {
        title: input.title ?? "",
        parent_page_id: input.parentId,
      }),
    onSuccess: () => {
      const s = requireScope(scope);
      void queryClient.invalidateQueries({
        queryKey: queryKeys.recentPagesAll(s.userId, s.workspaceId),
      });
      return queryClient.invalidateQueries({
        queryKey: queryKeys.pageTrees(s.userId, s.workspaceId),
      });
    },
  });
}

interface RenameContext {
  snapshot: [QueryKey, unknown][];
}

/** Rename is the only optimistic mutation: the cache is patched and rolled back on error. */
export function useRenamePage() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation<PageDetail, Error, { pageId: string; title: string }, RenameContext>({
    mutationFn: ({ pageId, title }) =>
      updatePage(requireScope(scope).workspaceId, pageId, { title }),
    onMutate: async ({ pageId, title }) => {
      const s = requireScope(scope);
      const pagesKey = queryKeys.pages(s.userId, s.workspaceId);
      await queryClient.cancelQueries({ queryKey: pagesKey });
      const snapshot = queryClient.getQueriesData({ queryKey: pagesKey });
      queryClient.setQueriesData<PageNode[]>(
        { queryKey: queryKeys.pageTrees(s.userId, s.workspaceId) },
        (old) => old?.map((node) => (node.id === pageId ? { ...node, title } : node)),
      );
      queryClient.setQueryData<PageDetail>(
        queryKeys.pageDetail(s.userId, s.workspaceId, pageId),
        (old) => (old ? { ...old, title } : old),
      );
      return { snapshot };
    },
    onError: (_error, _vars, context) => {
      for (const [key, data] of context?.snapshot ?? []) queryClient.setQueryData(key, data);
    },
    onSettled: () => {
      const s = requireScope(scope);
      return queryClient.invalidateQueries({ queryKey: queryKeys.pages(s.userId, s.workspaceId) });
    },
  });
}

/** Sets or clears (null) a page's emoji icon; optimistic like rename. */
export function useSetPageIcon() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation<PageDetail, Error, { pageId: string; icon: string | null }, RenameContext>({
    mutationFn: ({ pageId, icon }) => updatePage(requireScope(scope).workspaceId, pageId, { icon }),
    onMutate: async ({ pageId, icon }) => {
      const s = requireScope(scope);
      const pagesKey = queryKeys.pages(s.userId, s.workspaceId);
      await queryClient.cancelQueries({ queryKey: pagesKey });
      const snapshot = queryClient.getQueriesData({ queryKey: pagesKey });
      queryClient.setQueriesData<PageNode[]>(
        { queryKey: queryKeys.pageTrees(s.userId, s.workspaceId) },
        (old) => old?.map((node) => (node.id === pageId ? { ...node, icon } : node)),
      );
      queryClient.setQueryData<PageDetail>(
        queryKeys.pageDetail(s.userId, s.workspaceId, pageId),
        (old) => (old ? { ...old, icon } : old),
      );
      return { snapshot };
    },
    onError: (_error, _vars, context) => {
      for (const [key, data] of context?.snapshot ?? []) queryClient.setQueryData(key, data);
    },
    onSettled: () => {
      const s = requireScope(scope);
      return queryClient.invalidateQueries({ queryKey: queryKeys.pages(s.userId, s.workspaceId) });
    },
  });
}

export function useMovePage() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { pageId: string; parentId: string | null }) =>
      updatePage(requireScope(scope).workspaceId, input.pageId, {
        move: { parent_page_id: input.parentId },
      }),
    onSuccess: () => {
      const s = requireScope(scope);
      return queryClient.invalidateQueries({ queryKey: queryKeys.pages(s.userId, s.workspaceId) });
    },
  });
}

export function useArchivePage() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (pageId: string) => archivePage(requireScope(scope).workspaceId, pageId),
    onSuccess: (_data, pageId) => {
      const s = requireScope(scope);
      queryClient.removeQueries({
        queryKey: queryKeys.pageDetail(s.userId, s.workspaceId, pageId),
      });
      // Archived pages leave recent pages and search results too.
      void queryClient.invalidateQueries({
        queryKey: queryKeys.recentPagesAll(s.userId, s.workspaceId),
      });
      void queryClient.invalidateQueries({
        queryKey: queryKeys.searchAll(s.userId, s.workspaceId),
      });
      return queryClient.invalidateQueries({
        queryKey: queryKeys.pageTrees(s.userId, s.workspaceId),
      });
    },
  });
}
