import { api } from "./client";
import {
  evaluationSummaryListSchema,
  modelListSchema,
  raiOverviewSchema,
  securityEventListSchema,
  type EvaluationSummary,
  type ModelArtifact,
  type RaiOverview,
  type SecurityEvent,
} from "./responsible-ai-schemas";

// Responsible AI routes (m6-m8-integration-contract.md section 5). Owners only: everyone
// else gets 404, which the UI shows as "not available".
const base = (workspaceId: string) => `/workspaces/${workspaceId}/responsible-ai`;

export function getRaiOverview(workspaceId: string, signal?: AbortSignal): Promise<RaiOverview> {
  return api.request({ path: `${base(workspaceId)}/overview`, schema: raiOverviewSchema, signal });
}

export function listSecurityEvents(
  workspaceId: string,
  params: { category?: string | null; limit?: number },
  signal?: AbortSignal,
): Promise<SecurityEvent[]> {
  return api.request({
    path: `${base(workspaceId)}/security-events`,
    query: { category: params.category ?? null, limit: params.limit ?? 50 },
    schema: securityEventListSchema,
    signal,
  });
}

export function listRaiModels(workspaceId: string, signal?: AbortSignal): Promise<ModelArtifact[]> {
  return api.request({ path: `${base(workspaceId)}/models`, schema: modelListSchema, signal });
}

export function listRaiEvaluations(
  workspaceId: string,
  signal?: AbortSignal,
): Promise<EvaluationSummary[]> {
  return api.request({
    path: `${base(workspaceId)}/evaluations`,
    schema: evaluationSummaryListSchema,
    signal,
  });
}
