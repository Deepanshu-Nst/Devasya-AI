import { z } from "zod";

import { citationSchema } from "./ask-schemas";
import { changesetSummarySchema } from "./changesets-schemas";
import { paginatedSchema } from "./schemas";

// Response shapes from docs/architecture/m4-m5-integration-contract.md section 1 and
// apps/api/src/devasya_api/domain/agents.py.
const id = z.guid();

export const runStatusSchema = z.enum([
  "queued",
  "planning",
  "running",
  "waiting_approval",
  "completed",
  "failed",
  "cancelled",
]);
export type RunStatus = z.infer<typeof runStatusSchema>;

export const planStepStatusSchema = z.enum(["pending", "running", "done", "failed", "skipped"]);
export type PlanStepStatus = z.infer<typeof planStepStatusSchema>;

export const planStepSchema = z.object({
  index: z.number(),
  title: z.string(),
  tool: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
  status: planStepStatusSchema.default("pending"),
  /** M9: why a failed step failed (tool error code), when the server records it. */
  error_code: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
});
export type PlanStep = z.infer<typeof planStepSchema>;

/** The agent's citation may lack some M3 fields (source_revision can be null). */
export const runCitationSchema = citationSchema.extend({
  ordinal: z.number().default(0),
  source_revision: z
    .number()
    .nullish()
    .transform((value) => value ?? 0),
  page_title: z.string().default(""),
  heading_path: z.array(z.string()).default([]),
  excerpt: z.string().default(""),
  route: z.string().default(""),
});
export type RunCitation = z.infer<typeof runCitationSchema>;

/** M6 workflows (m6-m8-integration-contract.md section 2). `delegate` is the M4 agent. */
export const workflowSchema = z.enum([
  "delegate",
  "research",
  "plan_execute",
  "maintenance",
  "complex",
]);
export type Workflow = z.infer<typeof workflowSchema>;

export const runOutcomeSchema = z.enum(["succeeded", "partial", "failed"]);
export type RunOutcome = z.infer<typeof runOutcomeSchema>;

export const runStepCountsSchema = z.object({
  done: z.number().default(0),
  failed: z.number().default(0),
  not_run: z.number().default(0),
});
export type RunStepCounts = z.infer<typeof runStepCountsSchema>;

export const agentRunSchema = z.object({
  id,
  workspace_id: id,
  workflow: workflowSchema.default("delegate"),
  context: z
    .record(z.string(), z.unknown())
    .nullish()
    .transform((value) => value ?? {}),
  conversation_id: id.nullable(),
  source: z.enum(["web", "voice", "mcp"]),
  request: z.string(),
  status: runStatusSchema,
  current_step: z.string().nullable(),
  plan: z.array(planStepSchema),
  summary: z.string().nullable(),
  result: z.object({
    citations: z.array(runCitationSchema).default([]),
    changeset_ids: z.array(id).default([]),
    answer: z
      .string()
      .nullish()
      .transform((value) => value ?? null),
    /**
     * M9 truthful outcome of a completed run: `partial` when some steps failed. Older
     * payloads omit it; an unknown value from a newer server is treated as absent.
     */
    outcome: runOutcomeSchema
      .nullish()
      .catch(null)
      .transform((value) => value ?? null),
    /** M9 step counts (`not_run`: planned but never executed). */
    steps: runStepCountsSchema
      .nullish()
      .catch(null)
      .transform((value) => value ?? null),
  }),
  usage: z.object({
    steps: z.number().default(0),
    tool_calls: z.number().default(0),
    llm_calls: z.number().default(0),
    prompt_tokens: z.number().default(0),
    completion_tokens: z.number().default(0),
    external_calls: z.number().default(0),
  }),
  limits: z.record(z.string(), z.unknown()),
  error_code: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  started_at: z.string().nullable(),
  completed_at: z.string().nullable(),
});
export type AgentRun = z.infer<typeof agentRunSchema>;
export const agentRunPageSchema = paginatedSchema(agentRunSchema);

export const agentRunEventSchema = z.object({
  seq: z.number(),
  type: z.string(),
  payload: z.record(z.string(), z.unknown()).default({}),
  created_at: z.string().optional(),
});
export type AgentRunEvent = z.infer<typeof agentRunEventSchema>;

export const toolCallSchema = z.object({
  id,
  tool_name: z.string(),
  origin: z.string(),
  permission: z.string(),
  status: z.string(),
  error_code: z.string().nullable(),
  duration_ms: z.number().nullable(),
  changeset_id: id.nullable(),
  created_at: z.string(),
});
export type ToolCall = z.infer<typeof toolCallSchema>;

/**
 * One supervisor subtask (`AgentSubtaskView`). `agent` and `status` stay strings so an
 * unknown value from a newer server never hides the whole run; the trace normalizes them.
 */
export const agentSubtaskSchema = z.object({
  id,
  key: z.string(),
  agent: z.string(),
  title: z.string(),
  depends_on: z.array(z.string()).default([]),
  status: z.string(),
  attempts: z.number().default(0),
  error_code: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
  output: z
    .record(z.string(), z.unknown())
    .nullish()
    .transform((value) => value ?? {}),
  started_at: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
  completed_at: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
});
export type AgentSubtask = z.infer<typeof agentSubtaskSchema>;

export const agentRunDetailSchema = z.object({
  run: agentRunSchema,
  events: z.array(agentRunEventSchema),
  tool_calls: z.array(toolCallSchema),
  changesets: z.array(changesetSummarySchema),
  subtasks: z.array(agentSubtaskSchema).default([]),
});
export type AgentRunDetail = z.infer<typeof agentRunDetailSchema>;

/** The SSE frame data is `{seq, type, payload}`; the event name equals `type`. */
export const agentSseDataSchema = z.object({
  seq: z.number(),
  type: z.string(),
  payload: z.record(z.string(), z.unknown()).default({}),
});

export const TERMINAL_RUN_STATUSES: readonly RunStatus[] = ["completed", "failed", "cancelled"];
export function isTerminalStatus(status: RunStatus): boolean {
  return TERMINAL_RUN_STATUSES.includes(status);
}
