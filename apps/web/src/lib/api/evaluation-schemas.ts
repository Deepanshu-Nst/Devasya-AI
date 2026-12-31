import { z } from "zod";

// Shapes of ml/evaluation/reports/<run_id>/report.json as written by
// ml/src/devasya_ml/evaluation/report.py (EvaluationReport) and served unchanged by
// GET /api/v1/evaluation/reports/{run_id}. Reports hold aggregate metrics and synthetic
// query ids only. Per-query scores are not read by the dashboard and are stripped here.
// `answers`-kind reports come from another writer: only the shared header fields are read.

export const reportKindSchema = z.string();

export const reportListItemSchema = z.object({
  run_id: z.string(),
  created_at: z.string(),
  kind: reportKindSchema,
  title: z.string(),
  dataset: z.string().nullable(),
  dataset_version: z.string().nullable(),
  summary: z.record(z.string(), z.union([z.number(), z.string()])),
});
export type ReportListItem = z.infer<typeof reportListItemSchema>;
export const reportListSchema = z.object({ reports: z.array(reportListItemSchema) });

const metricMap = z.record(z.string(), z.number());

export const latencySummarySchema = z.object({
  count: z.number(),
  mean_ms: z.number(),
  p50_ms: z.number(),
  p95_ms: z.number(),
  max_ms: z.number(),
});
export type LatencySummary = z.infer<typeof latencySummarySchema>;

const datasetRefSchema = z.object({
  name: z.string(),
  version: z.string(),
  split: z.string(),
  num_queries: z.number(),
  num_pages: z.number(),
  num_blocks: z.number(),
  synthetic: z.boolean().default(true),
});

const abstentionSchema = z.object({
  score_name: z.string(),
  threshold: z.number(),
  accuracy: z.number(),
  false_abstention_rate: z.number(),
  false_answer_rate: z.number(),
  mean_top_score_answerable: z.number(),
  mean_top_score_unanswerable: z.number(),
});
export type Abstention = z.infer<typeof abstentionSchema>;

export const modeReportSchema = z.object({
  name: z.string(),
  description: z.string(),
  scored_queries: z.number(),
  /** Keys such as "recall@5", "recall@10", "mrr@10", "ndcg@10". */
  overall: metricMap,
  by_type: z.record(z.string(), metricMap),
  latency: latencySummarySchema,
  abstention: abstentionSchema.nullish(),
});
export type ModeReport = z.infer<typeof modeReportSchema>;

export const comparisonSchema = z.object({
  baseline: z.string(),
  candidate: z.string(),
  metric: z.string(),
  baseline_value: z.number(),
  candidate_value: z.number(),
  delta: z.number(),
  ci_low: z.number(),
  ci_high: z.number(),
  significant: z.boolean(),
});
export type Comparison = z.infer<typeof comparisonSchema>;

export const rerankEffectSchema = z.object({
  baseline: z.string(),
  candidate: z.string(),
  k: z.number(),
  queries: z.number(),
  moved_up: z.number(),
  moved_down: z.number(),
  dropped_out: z.number(),
  entered: z.number(),
  improved_queries: z.number(),
  worsened_queries: z.number(),
  unchanged_queries: z.number(),
});
export type RerankEffect = z.infer<typeof rerankEffectSchema>;

export const benchmarkSizeSchema = z.object({
  blocks: z.number(),
  pages: z.number(),
  seed_seconds: z.number(),
  index_seconds: z.number(),
  embed_seconds: z.number(),
  embedding_blocks_per_second: z.number(),
  model_load_seconds: z.record(z.string(), z.number()),
  /** Keyed by system or stage name, e.g. "hybrid", "rerank (stage)". */
  latency: z.record(z.string(), latencySummarySchema),
  candidates: z.record(z.string(), z.number()),
  blocks_table_bytes: z.number(),
  block_embeddings_table_bytes: z.number(),
  block_embeddings_index_bytes: z.number(),
  blocks_index_bytes: z.number(),
  rss_mb_after_index: z.number(),
  rss_mb_peak: z.number(),
});
export type BenchmarkSize = z.infer<typeof benchmarkSizeSchema>;

export const trainingSummarySchema = z.object({
  ran: z.boolean(),
  status: z.string(),
  base_model: z.string(),
  base_revision: z.string(),
  artifact_version: z.string().nullable().optional(),
  train_examples: z.number().default(0),
  epochs: z.number().default(0),
  seconds: z.number().default(0),
  final_loss: z.number().nullable().optional(),
  config: z.record(z.string(), z.string()).default({}),
});
export type TrainingSummary = z.infer<typeof trainingSummarySchema>;

const modelRefSchema = z.object({
  role: z.string(),
  name: z.string(),
  revision: z.string(),
  dimensions: z.number().nullish(),
  device: z.string().nullish(),
});

export const reportSchema = z.object({
  schema_version: z.number().default(1),
  run_id: z.string(),
  kind: reportKindSchema,
  created_at: z.string(),
  title: z.string(),
  dataset: z.union([datasetRefSchema, z.string()]).nullish(),
  dataset_version: z.string().nullish(),
  config: z
    .object({
      seed: z.number(),
      top_k: z.number(),
      lexical_candidates: z.number(),
      semantic_candidates: z.number(),
      rrf_k: z.number(),
      rerank_candidates: z.number(),
      models: z.array(modelRefSchema).default([]),
    })
    .nullish()
    // `answers` reports carry a different config (LLM and Ask settings); it is not shown.
    .catch(null),
  environment: z
    .object({ hardware: z.string(), git_sha: z.string(), git_dirty: z.boolean() })
    .nullish(),
  modes: z.array(modeReportSchema).default([]),
  comparisons: z.array(comparisonSchema).default([]),
  rerank_effects: z.array(rerankEffectSchema).default([]),
  benchmarks: z.array(benchmarkSizeSchema).default([]),
  training: trainingSummarySchema.nullish(),
  summary: z.record(z.string(), z.union([z.number(), z.string()])).default({}),
  conclusions: z.array(z.string()).default([]),
  limitations: z.array(z.string()).default([]),
});
export type Report = z.infer<typeof reportSchema>;
