import { api } from "./client";
import { searchResponseSchema, type SearchMode, type SearchResponse } from "./search-schemas";

export interface SearchInput {
  query: string;
  mode?: SearchMode;
  topK?: number;
}

export function searchWorkspace(
  workspaceId: string,
  input: SearchInput,
  signal?: AbortSignal,
): Promise<SearchResponse> {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/search`,
    body: { query: input.query, mode: input.mode ?? "hybrid", top_k: input.topK ?? 10 },
    schema: searchResponseSchema,
    signal,
  });
}
