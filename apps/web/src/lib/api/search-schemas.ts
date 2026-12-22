import { z } from "zod";

// Response shapes from docs/architecture/m3-integration-contract.md section 6.
const id = z.guid();

export const searchModeSchema = z.enum(["hybrid", "lexical", "semantic"]);
export type SearchMode = z.infer<typeof searchModeSchema>;

export const searchHitSchema = z.object({
  rank: z.number(),
  block_id: id,
  source_block_id: z.string().nullable(),
  page_id: id,
  page_title: z.string(),
  heading_path: z.array(z.string()),
  block_type: z.string(),
  excerpt: z.string(),
  source_revision: z.number(),
  scores: z.object({
    lexical_rank: z.number().nullable(),
    semantic_rank: z.number().nullable(),
    rrf: z.number(),
    rerank: z.number().nullable(),
  }),
  citation: z.object({
    page_id: id,
    block_id: id,
    source_block_id: z.string().nullable(),
    /** Web route: /pages/{page_id}?workspace=…&block=… */
    route: z.string(),
  }),
});
export type SearchHit = z.infer<typeof searchHitSchema>;

export const searchResponseSchema = z.object({
  results: z.array(searchHitSchema),
  diagnostics: z.object({
    lexical_candidates: z.number(),
    semantic_candidates: z.number(),
    fused_candidates: z.number(),
    reranked: z.boolean(),
    semantic_available: z.boolean(),
    timings_ms: z.record(z.string(), z.number()),
  }),
});
export type SearchResponse = z.infer<typeof searchResponseSchema>;
