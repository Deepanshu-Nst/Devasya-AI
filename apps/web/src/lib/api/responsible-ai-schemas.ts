import { z } from "zod";

// Response shapes from docs/architecture/m6-m8-integration-contract.md section 5. The contract
// lists what each route reports, not every field name; parts that are absent stay absent in
// the UI (never a placeholder number).

const counts = z.record(z.string(), z.number());
const optionalString = z
  .string()
  .nullish()
  .transform((value) => value ?? null);
const optionalNumber = z
  .number()
  .nullish()
  .transform((value) => value ?? null);

/** Accepts a bare array or an envelope with the array under one of `keys`. */
function listOf<T extends z.ZodType>(item: T, keys: readonly string[]) {
  return z.preprocess((value) => {
    if (Array.isArray(value)) return value;
    if (typeof value === "object" && value !== null) {
      for (const key of keys) {
        const inner = (value as Record<string, unknown>)[key];
        if (Array.isArray(inner)) return inner;
      }
    }
    return value;
  }, z.array(item));
}

export const raiOverviewSchema = z.object({
  window_days: optionalNumber,
  security_events: z
    .object({
      total: optionalNumber,
      by_category: counts.default({}),
      by_source: counts.default({}),
    })
    .nullish()
    .transform((value) => value ?? null),
  agent_runs: z
    .object({
      by_status: counts.default({}),
      verification: counts.default({}),
    })
    .nullish()
    .transform((value) => value ?? null),
  ask: z
    .object({
      answers: optionalNumber,
      abstentions: optionalNumber,
    })
    .nullish()
    .transform((value) => value ?? null),
  graph: z
    .object({
      inferred: optionalNumber,
      confirmed: optionalNumber,
      rejected: optionalNumber,
    })
    .nullish()
    .transform((value) => value ?? null),
  retention: z
    .record(z.string(), z.union([z.number(), z.string(), z.boolean(), z.null()]))
    .nullish()
    .transform((value) => value ?? null),
});
export type RaiOverview = z.infer<typeof raiOverviewSchema>;

export const securityEventSchema = z.object({
  id: z.union([z.number(), z.string()]),
  category: z.string(),
  source: z.string(),
  severity: z.string(),
  detector: z.string(),
  details: z
    .record(z.string(), z.unknown())
    .nullish()
    .transform((value) => value ?? {}),
  run_id: optionalString,
  created_at: z.string(),
});
export type SecurityEvent = z.infer<typeof securityEventSchema>;
export const securityEventListSchema = listOf(securityEventSchema, ["items", "events"]);

const metricValue = z.union([z.number(), z.string(), z.boolean(), z.null()]);

export const modelArtifactSchema = z.object({
  task: z.string(),
  name: z.string(),
  version: z.string(),
  base_model: optionalString,
  dataset_version: optionalString,
  metrics: z
    .record(z.string(), metricValue)
    .nullish()
    .transform((value) => value ?? {}),
  sha256: optionalString,
  loaded: z.boolean().nullish(),
  active: z.boolean().nullish(),
  valid: z.boolean().nullish(),
  created_at: optionalString,
});
export type ModelArtifact = z.infer<typeof modelArtifactSchema>;
export const modelListSchema = listOf(modelArtifactSchema, ["items", "models", "artifacts"]);

export const evaluationSummarySchema = z.object({
  kind: z.string(),
  run_id: z.string(),
  title: optionalString,
  dataset: z
    .union([z.string(), z.object({ name: z.string() }).loose()])
    .nullish()
    .transform((value) => (value == null ? null : typeof value === "string" ? value : value.name)),
  dataset_version: optionalString,
  synthetic: z.boolean().nullish(),
  git_sha: optionalString,
  created_at: z.string(),
  summary: z
    .record(z.string(), metricValue)
    .nullish()
    .transform((value) => value ?? {}),
});
export type EvaluationSummary = z.infer<typeof evaluationSummarySchema>;
export const evaluationSummaryListSchema = listOf(evaluationSummarySchema, [
  "items",
  "evaluations",
  "reports",
]);
