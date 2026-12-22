import { z } from "zod";

import { api } from "./client";
import {
  bootstrapSchema,
  pageDetailSchema,
  pageNodePageSchema,
  recentPagesSchema,
  type Bootstrap,
  type PageDetail,
  type PageNode,
  type PageOrigin,
  type RecentPage,
} from "./schemas";

const MAX_TREE_PAGES = 50;

export function bootstrap(signal?: AbortSignal): Promise<Bootstrap> {
  return api.request({ method: "POST", path: "/me/bootstrap", schema: bootstrapSchema, signal });
}

/** All non-archived children of `parentId` (root when null), following cursors. */
export async function listPageChildren(
  workspaceId: string,
  parentId: string | null,
  signal?: AbortSignal,
): Promise<PageNode[]> {
  const items: PageNode[] = [];
  let cursor: string | null = null;
  for (let i = 0; i < MAX_TREE_PAGES; i += 1) {
    const page: z.infer<typeof pageNodePageSchema> = await api.request({
      path: `/workspaces/${workspaceId}/pages/tree`,
      query: { parent_id: parentId, limit: 100, cursor },
      schema: pageNodePageSchema,
      signal,
    });
    items.push(...page.items);
    if (!page.next_cursor) break;
    cursor = page.next_cursor;
  }
  return items;
}

export function getPage(
  workspaceId: string,
  pageId: string,
  signal?: AbortSignal,
): Promise<PageDetail> {
  return api.request({
    path: `/workspaces/${workspaceId}/pages/${pageId}`,
    schema: pageDetailSchema,
    signal,
  });
}

export interface CreatePageInput {
  title?: string;
  icon?: string | null;
  parent_page_id?: string | null;
  after_page_id?: string | null;
}

export function createPage(workspaceId: string, input: CreatePageInput): Promise<PageDetail> {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/pages`,
    body: input,
    schema: pageDetailSchema,
  });
}

export interface UpdatePageInput {
  title?: string;
  icon?: string | null;
  move?: {
    parent_page_id: string | null;
    after_page_id?: string | null;
    before_page_id?: string | null;
  };
}

export function updatePage(
  workspaceId: string,
  pageId: string,
  input: UpdatePageInput,
): Promise<PageDetail> {
  return api.request({
    method: "PATCH",
    path: `/workspaces/${workspaceId}/pages/${pageId}`,
    body: input,
    schema: pageDetailSchema,
  });
}

export function archivePage(workspaceId: string, pageId: string): Promise<void> {
  return api.request({
    method: "DELETE",
    path: `/workspaces/${workspaceId}/pages/${pageId}`,
    schema: null,
  });
}

/** Recently created or updated pages, newest first, optionally only those of one origin. */
export async function listRecentPages(
  workspaceId: string,
  options: { origin?: PageOrigin; limit?: number } = {},
  signal?: AbortSignal,
): Promise<RecentPage[]> {
  const page = await api.request({
    path: `/workspaces/${workspaceId}/pages/recent`,
    query: { limit: options.limit ?? 20, origin: options.origin },
    schema: recentPagesSchema,
    signal,
  });
  return page.items;
}
