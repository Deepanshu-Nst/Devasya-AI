import { z } from "zod";

import { paginatedSchema } from "./schemas";

// Response shapes from docs/architecture/m6-m8-integration-contract.md section 3.
// Fields the contract does not pin down are optional: the UI hides what is missing instead
// of showing a made-up value.
const id = z.guid();
const optionalString = z
  .string()
  .nullish()
  .transform((value) => value ?? null);
const optionalNumber = z
  .number()
  .nullish()
  .transform((value) => value ?? null);

export const NODE_TYPES = [
  "person",
  "organization",
  "project",
  "document",
  "page",
  "task",
  "decision",
  "event",
  "concept",
  "topic",
  "tool",
  "custom",
] as const;
export type NodeType = (typeof NODE_TYPES)[number];

export const edgeStatusSchema = z.enum(["inferred", "confirmed", "rejected", "deleted"]);
export type EdgeStatus = z.infer<typeof edgeStatusSchema>;

export const graphNodeSchema = z.object({
  id,
  type: z.string(),
  custom_type: optionalString,
  name: z.string(),
  aliases: z.array(z.string()).default([]),
  summary: optionalString,
  confidence: optionalNumber,
  mention_count: optionalNumber,
  page_id: id.nullish().transform((value) => value ?? null),
  extraction_method: optionalString,
  model_version: optionalString,
  created_at: optionalString,
  updated_at: optionalString,
});
export type GraphNode = z.infer<typeof graphNodeSchema>;
export const graphNodePageSchema = paginatedSchema(graphNodeSchema);

export const graphEdgeSchema = z.object({
  id,
  source_node_id: id,
  target_node_id: id,
  type: z.string(),
  status: edgeStatusSchema,
  basis: z.string(),
  confidence: optionalNumber,
  weight: optionalNumber,
  extraction_method: optionalString,
  model_version: optionalString,
  decided_at: optionalString,
});
export type GraphEdge = z.infer<typeof graphEdgeSchema>;

export const graphEvidenceSchema = z.object({
  page_id: id,
  page_title: optionalString,
  route: optionalString,
  source_block_id: optionalString,
  snippet: z
    .string()
    .nullish()
    .transform((value) => value ?? ""),
  confidence: optionalNumber,
  extraction_method: optionalString,
  model_version: optionalString,
  created_at: optionalString,
});
export type GraphEvidence = z.infer<typeof graphEvidenceSchema>;

/** `explanation` is a sentence or a small object of named reasons. */
const explanationSchema = z
  .union([z.string(), z.record(z.string(), z.unknown())])
  .nullish()
  .transform((value) => value ?? null);
export type Explanation = z.infer<typeof explanationSchema>;

export const graphNodeDetailSchema = z.object({
  node: graphNodeSchema,
  evidence: z.array(graphEvidenceSchema).default([]),
  degree: optionalNumber,
  explanation: explanationSchema,
});
export type GraphNodeDetail = z.infer<typeof graphNodeDetailSchema>;

export const graphEdgeDetailSchema = z.object({
  edge: graphEdgeSchema,
  evidence: z.array(graphEvidenceSchema).default([]),
  explanation: explanationSchema,
  source: graphNodeSchema.nullish().transform((value) => value ?? null),
  target: graphNodeSchema.nullish().transform((value) => value ?? null),
});
export type GraphEdgeDetail = z.infer<typeof graphEdgeDetailSchema>;

export const subgraphSchema = z.object({
  nodes: z.array(graphNodeSchema),
  edges: z.array(graphEdgeSchema),
  truncated: z.boolean().default(false),
});
export type Subgraph = z.infer<typeof subgraphSchema>;

const countsSchema = z.record(z.string(), z.number());
export const graphStatsSchema = z.object({
  nodes_by_type: countsSchema.optional(),
  edges_by_status: countsSchema.optional(),
  pages: z
    .object({
      extracted: z.number().optional(),
      pending: z.number().optional(),
      failed: z.number().optional(),
    })
    .optional(),
  extractor_version: optionalString,
  model_versions: z
    .union([z.array(z.string()), z.record(z.string(), z.string().nullable())])
    .optional(),
});
export type GraphStats = z.infer<typeof graphStatsSchema>;

export const mergeCandidateStatusSchema = z.enum(["open", "approved", "merged", "dismissed"]);
export type MergeCandidateStatus = z.infer<typeof mergeCandidateStatusSchema>;

export const mergeCandidateSchema = z.object({
  id,
  node_id: id,
  duplicate_node_id: id,
  score: z.number(),
  reasons: z
    .record(z.string(), z.unknown())
    .nullish()
    .transform((value) => value ?? {}),
  status: mergeCandidateStatusSchema,
  node: graphNodeSchema.nullish().transform((value) => value ?? null),
  duplicate: graphNodeSchema.nullish().transform((value) => value ?? null),
  created_at: optionalString,
  decided_at: optionalString,
});
export type MergeCandidate = z.infer<typeof mergeCandidateSchema>;

/** The contract says "list": accept a bare array or a `{items}` envelope. */
export const mergeCandidateListSchema = z.union([
  z.array(mergeCandidateSchema),
  z.object({ items: z.array(mergeCandidateSchema) }).transform((v) => v.items),
]);

/** One insight item. Its exact shape is not pinned down; see `insightText`. */
const insightItemSchema = z.record(z.string(), z.unknown());
export type InsightItem = z.infer<typeof insightItemSchema>;

export const graphInsightsSchema = z.object({
  central_entities: z.array(insightItemSchema).default([]),
  communities: z.array(insightItemSchema).default([]),
  knowledge_gaps: z.array(insightItemSchema).default([]),
  contradictions: z.array(insightItemSchema).default([]),
  related_projects: z.array(insightItemSchema).default([]),
});
export type GraphInsights = z.infer<typeof graphInsightsSchema>;

/** The `graph` block of an Ask answer (JSON response and SSE `graph` event). */
export const askGraphEntitySchema = z.object({
  id: z.string().nullish(),
  name: z.string(),
  type: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
  confidence: optionalNumber,
});
export type AskGraphEntity = z.infer<typeof askGraphEntitySchema>;

const factEndSchema = z
  .union([z.string(), z.object({ name: z.string() }).loose()])
  .transform((value) => (typeof value === "string" ? value : value.name));

export const askGraphFactSchema = z.object({
  source: factEndSchema,
  type: z.string(),
  target: factEndSchema,
  status: z.string(),
  confidence: optionalNumber,
});
export type AskGraphFact = z.infer<typeof askGraphFactSchema>;

export const askGraphSchema = z.object({
  entities: z.array(askGraphEntitySchema).default([]),
  facts: z.array(askGraphFactSchema).default([]),
  /** Optional model/extractor version(s) of the graph used for this answer. */
  model_version: optionalString,
  extractor_version: optionalString,
});
export type AskGraph = z.infer<typeof askGraphSchema>;
