import { api } from "./client";
import { workspaceSummarySchema, type WorkspaceSummary } from "./schemas";

/** Creates the caller's separate sample workspace, or returns it when it already exists. */
export function createSampleWorkspace(): Promise<WorkspaceSummary> {
  return api.request({
    method: "POST",
    path: "/me/sample-workspace",
    schema: workspaceSummarySchema,
  });
}

/** Deletes a workspace. The API only allows this for the caller's own sample workspace. */
export function deleteWorkspace(workspaceId: string): Promise<void> {
  return api.request({
    method: "DELETE",
    path: `/workspaces/${workspaceId}`,
    schema: null,
  });
}
