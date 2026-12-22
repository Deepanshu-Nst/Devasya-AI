import { api } from "./client";
import {
  graphEdgeDetailSchema,
  graphEdgeSchema,
  graphInsightsSchema,
  graphNodeDetailSchema,
  graphNodePageSchema,
  graphStatsSchema,
  mergeCandidateListSchema,
  mergeCandidateSchema,
  subgraphSchema,
  type EdgeStatus,
  type GraphEdge,
  type GraphEdgeDetail,
  type GraphInsights,
  type GraphNodeDetail,
  type GraphStats,
  type MergeCandidate,
  type MergeCandidateStatus,
  type Subgraph,
} from "./graph-schemas";

// Knowledge graph routes (m6-m8-integration-contract.md section 3).
const base = (workspaceId: string) => `/workspaces/${workspaceId}/graph`;
const seg = encodeURIComponent;

export const GRAPH_MAX_DEPTH = 2;
export const GRAPH_NODE_PAGE_LIMIT = 50;

export function getGraphStats(workspaceId: string, signal?: AbortSignal): Promise<GraphStats> {
  return api.request({ path: `${base(workspaceId)}/stats`, schema: graphStatsSchema, signal });
}

export function listGraphNodes(
  workspaceId: string,
  params: { q?: string; type?: string | null; cursor?: string | null; limit?: number },
  signal?: AbortSignal,
) {
  return api.request({
    path: `${base(workspaceId)}/nodes`,
    query: {
      q: params.q || null,
      type: params.type || null,
      cursor: params.cursor ?? null,
      limit: params.limit ?? GRAPH_NODE_PAGE_LIMIT,
    },
    schema: graphNodePageSchema,
    signal,
  });
}

export function getGraphNode(
  workspaceId: string,
  nodeId: string,
  signal?: AbortSignal,
): Promise<GraphNodeDetail> {
  return api.request({
    path: `${base(workspaceId)}/nodes/${seg(nodeId)}`,
    schema: graphNodeDetailSchema,
    signal,
  });
}

export function getNeighborhood(
  workspaceId: string,
  nodeId: string,
  params: { depth: 1 | 2; limit?: number; edgeStatus?: EdgeStatus | null },
  signal?: AbortSignal,
): Promise<Subgraph> {
  return api.request({
    path: `${base(workspaceId)}/nodes/${seg(nodeId)}/neighborhood`,
    query: {
      depth: params.depth,
      limit: params.limit ?? null,
      edge_status: params.edgeStatus ?? null,
    },
    schema: subgraphSchema,
    signal,
  });
}

export function getGraphEdge(
  workspaceId: string,
  edgeId: string,
  signal?: AbortSignal,
): Promise<GraphEdgeDetail> {
  return api.request({
    path: `${base(workspaceId)}/edges/${seg(edgeId)}`,
    schema: graphEdgeDetailSchema,
    signal,
  });
}

export function decideGraphEdge(
  workspaceId: string,
  edgeId: string,
  decision: "confirm" | "reject",
): Promise<GraphEdge> {
  return api.request({
    method: "POST",
    path: `${base(workspaceId)}/edges/${seg(edgeId)}/decision`,
    body: { decision },
    schema: graphEdgeSchema,
  });
}

export function listMergeCandidates(
  workspaceId: string,
  status: MergeCandidateStatus | null,
  signal?: AbortSignal,
): Promise<MergeCandidate[]> {
  return api.request({
    path: `${base(workspaceId)}/merge-candidates`,
    query: { status },
    schema: mergeCandidateListSchema,
    signal,
  });
}

export function decideMergeCandidate(
  workspaceId: string,
  candidateId: string,
  decision: "approve" | "dismiss",
): Promise<MergeCandidate> {
  return api.request({
    method: "POST",
    path: `${base(workspaceId)}/merge-candidates/${seg(candidateId)}/decision`,
    body: { decision },
    schema: mergeCandidateSchema,
  });
}

export function getGraphInsights(
  workspaceId: string,
  signal?: AbortSignal,
): Promise<GraphInsights> {
  return api.request({
    path: `${base(workspaceId)}/insights`,
    schema: graphInsightsSchema,
    signal,
  });
}
