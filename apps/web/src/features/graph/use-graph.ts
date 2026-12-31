"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  decideGraphEdge,
  decideMergeCandidate,
  getGraphEdge,
  getGraphInsights,
  getGraphNode,
  getGraphStats,
  getNeighborhood,
  listGraphNodes,
  listMergeCandidates,
} from "@/lib/api/graph";
import type { EdgeStatus, MergeCandidateStatus } from "@/lib/api/graph-schemas";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope, type WorkspaceScope } from "../workspace/use-workspace";

function requireScope(scope: WorkspaceScope | null): WorkspaceScope {
  if (!scope) throw new Error("No workspace selected");
  return scope;
}

function useGraphKey(...parts: (string | number | null)[]) {
  const scope = useWorkspaceScope();
  const key = scope
    ? [...queryKeys.graph(scope.userId, scope.workspaceId), ...parts]
    : ["user", "pending", "graph", ...parts];
  return { scope, key };
}

export function useGraphStats() {
  const { scope, key } = useGraphKey("stats");
  return useQuery({
    queryKey: key,
    queryFn: ({ signal }) => getGraphStats(requireScope(scope).workspaceId, signal),
    enabled: scope !== null,
  });
}

export function useGraphNodes(q: string, type: string | null) {
  const { scope, key } = useGraphKey("nodes", q, type);
  return useInfiniteQuery({
    queryKey: key,
    queryFn: ({ pageParam, signal }) =>
      listGraphNodes(requireScope(scope).workspaceId, { q, type, cursor: pageParam }, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: scope !== null,
  });
}

export function useGraphNode(nodeId: string | null) {
  const { scope, key } = useGraphKey("node", nodeId);
  return useQuery({
    queryKey: key,
    queryFn: ({ signal }) => getGraphNode(requireScope(scope).workspaceId, nodeId!, signal),
    enabled: scope !== null && nodeId !== null,
  });
}

export function useNeighborhood(
  nodeId: string | null,
  depth: 1 | 2,
  edgeStatus: EdgeStatus | null,
) {
  const { scope, key } = useGraphKey("neighborhood", nodeId, depth, edgeStatus);
  return useQuery({
    queryKey: key,
    queryFn: ({ signal }) =>
      getNeighborhood(requireScope(scope).workspaceId, nodeId!, { depth, edgeStatus }, signal),
    enabled: scope !== null && nodeId !== null,
  });
}

export function useGraphEdge(edgeId: string | null) {
  const { scope, key } = useGraphKey("edge", edgeId);
  return useQuery({
    queryKey: key,
    queryFn: ({ signal }) => getGraphEdge(requireScope(scope).workspaceId, edgeId!, signal),
    enabled: scope !== null && edgeId !== null,
  });
}

export function useGraphInsights(enabled: boolean) {
  const { scope, key } = useGraphKey("insights");
  return useQuery({
    queryKey: key,
    queryFn: ({ signal }) => getGraphInsights(requireScope(scope).workspaceId, signal),
    enabled: enabled && scope !== null,
  });
}

export function useMergeCandidates(status: MergeCandidateStatus | null, enabled: boolean) {
  const { scope, key } = useGraphKey("merge-candidates", status);
  return useQuery({
    queryKey: key,
    queryFn: ({ signal }) => listMergeCandidates(requireScope(scope).workspaceId, status, signal),
    enabled: enabled && scope !== null,
  });
}

/** Decisions re-read the graph from the server; nothing is updated optimistically. */
function useGraphDecision<V>(call: (workspaceId: string, value: V) => Promise<unknown>) {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (value: V) => call(requireScope(scope).workspaceId, value),
    onSuccess: () => {
      const s = requireScope(scope);
      void queryClient.invalidateQueries({ queryKey: queryKeys.graph(s.userId, s.workspaceId) });
    },
  });
}

export function useDecideEdge() {
  return useGraphDecision(
    (workspaceId, input: { edgeId: string; decision: "confirm" | "reject" }) =>
      decideGraphEdge(workspaceId, input.edgeId, input.decision),
  );
}

export function useDecideMerge() {
  return useGraphDecision(
    (workspaceId, input: { candidateId: string; decision: "approve" | "dismiss" }) =>
      decideMergeCandidate(workspaceId, input.candidateId, input.decision),
  );
}
