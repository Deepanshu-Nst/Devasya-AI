import { api } from "./client";
import {
  changesetDetailSchema,
  changesetPageSchema,
  undoResponseSchema,
  type ChangesetStatus,
} from "./changesets-schemas";

export function listChangesets(
  workspaceId: string,
  filter: { status?: ChangesetStatus; runId?: string; cursor?: string | null },
  signal?: AbortSignal,
) {
  return api.request({
    path: `/workspaces/${workspaceId}/changesets`,
    query: { status: filter.status, run_id: filter.runId, limit: 50, cursor: filter.cursor },
    schema: changesetPageSchema,
    signal,
  });
}

export function getChangeset(workspaceId: string, changesetId: string, signal?: AbortSignal) {
  return api.request({
    path: `/workspaces/${workspaceId}/changesets/${changesetId}`,
    schema: changesetDetailSchema,
    signal,
  });
}

export function approveChangeset(workspaceId: string, changesetId: string) {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/changesets/${changesetId}/approve`,
    schema: changesetDetailSchema,
  });
}

export function rejectChangeset(workspaceId: string, changesetId: string) {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/changesets/${changesetId}/reject`,
    schema: changesetDetailSchema,
  });
}

export function undoChangeset(workspaceId: string, changesetId: string) {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/changesets/${changesetId}/undo`,
    schema: undoResponseSchema,
  });
}
