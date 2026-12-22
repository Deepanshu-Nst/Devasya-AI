import { z } from "zod";

import { paginatedSchema } from "./schemas";

// Response shapes from docs/architecture/m4-m5-integration-contract.md section 4 and
// apps/api/src/devasya_api/domain/changesets.py.
const id = z.guid();

export const changesetStatusSchema = z.enum([
  "draft",
  "awaiting_approval",
  "approved",
  "rejected",
  "applied",
  "failed",
  "reverted",
  "conflicted",
]);
export type ChangesetStatus = z.infer<typeof changesetStatusSchema>;

export const changesetSummarySchema = z.object({
  id,
  workspace_id: id,
  page_id: id.nullable(),
  page_title: z.string().nullable(),
  agent_run_id: id.nullable(),
  origin: z.string(),
  operation_type: z.string(),
  status: changesetStatusSchema,
  summary: z.string(),
  error_code: z.string().nullable(),
  reverts_changeset_id: id.nullable(),
  reverted_by_changeset_id: id.nullable(),
  created_at: z.string(),
  approved_at: z.string().nullable(),
  applied_at: z.string().nullable(),
  reverted_at: z.string().nullable(),
});
export type ChangesetSummary = z.infer<typeof changesetSummarySchema>;
export const changesetPageSchema = paginatedSchema(changesetSummarySchema);

export const blockViewSchema = z.object({
  block_id: z.string(),
  type: z.string(),
  text: z.string(),
  depth: z.number(),
  props: z.record(z.string(), z.unknown()).default({}),
});
export type BlockView = z.infer<typeof blockViewSchema>;

export const diffEntrySchema = z.object({
  kind: z.enum(["added", "removed", "changed", "unchanged"]),
  before: blockViewSchema.nullish().transform((value) => value ?? null),
  after: blockViewSchema.nullish().transform((value) => value ?? null),
});
export type DiffEntry = z.infer<typeof diffEntrySchema>;

const parentRefSchema = z.object({ id: id.nullable(), title: z.string().nullish() });

export const changesetPreviewSchema = z.object({
  page_title: z.string().default(""),
  title_change: z
    .object({ from: z.string(), to: z.string() })
    .nullish()
    .transform((value) => value ?? null),
  move: z
    .object({ from_parent: parentRefSchema, to_parent: parentRefSchema })
    .nullish()
    .transform((value) => value ?? null),
  diff: z.array(diffEntrySchema).default([]),
  diff_truncated: z.boolean().default(false),
});
export type ChangesetPreview = z.infer<typeof changesetPreviewSchema>;

export const changesetEventSchema = z.object({
  event: z.string(),
  detail: z.record(z.string(), z.unknown()).default({}),
  created_at: z.string(),
});
export type ChangesetEvent = z.infer<typeof changesetEventSchema>;

export const changesetDetailSchema = changesetSummarySchema.extend({
  source_revision: z.number().nullable(),
  resulting_revision: z.number().nullable(),
  operations: z.array(z.record(z.string(), z.unknown())),
  preview: changesetPreviewSchema,
  conflict: z.record(z.string(), z.unknown()).nullable(),
  events: z.array(changesetEventSchema),
});
export type ChangesetDetail = z.infer<typeof changesetDetailSchema>;

export const undoResponseSchema = z.object({
  revert: changesetDetailSchema,
  original: changesetDetailSchema,
});
export type UndoResponse = z.infer<typeof undoResponseSchema>;
