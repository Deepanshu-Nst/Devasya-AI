import { z } from "zod";

/** Contract section 3 (docs/architecture/m4-m5-integration-contract.md). */

export const MAX_BODY_BYTES = 1024 * 1024;
export const MAX_TEXT = 20000;
export const MAX_OPERATIONS = 200;
export const MAX_INSERT_BLOCKS = 200;
export const MAX_CHILD_DEPTH = 3;
/** Total blocks (including children) one insert operation may create. */
export const MAX_INSERT_TOTAL = 500;

export const BLOCK_TYPES = [
  "paragraph",
  "heading",
  "bulletListItem",
  "numberedListItem",
  "checkListItem",
  "quote",
  "codeBlock",
] as const;
export type BlockType = (typeof BLOCK_TYPES)[number];

const uuid = z.uuid();
const blockId = z.string().regex(/^[A-Za-z0-9_-]{1,128}$/);
const changesetId = z.string().regex(/^[A-Za-z0-9_.:-]{1,128}$/);
const fingerprint = z.string().regex(/^[0-9a-f]{64}$/);
// Plain text only: no NUL, CRLF folded to LF.
const text = z
  .string()
  .max(MAX_TEXT)
  .refine((v) => !v.includes("\u0000"), "NUL is not allowed")
  .transform((v) => v.replace(/\r\n?/g, "\n"));

export const propsSchema = z.strictObject({
  level: z.union([z.literal(1), z.literal(2), z.literal(3)]).optional(),
  checked: z.boolean().optional(),
  language: z
    .string()
    .regex(/^[A-Za-z0-9_+#.-]{1,64}$/)
    .optional(),
});
export type SpecProps = z.infer<typeof propsSchema>;

export interface BlockSpec {
  id: string;
  type: BlockType;
  props?: SpecProps | undefined;
  text: string;
  children?: BlockSpec[] | undefined;
}

function blockSpec(depth: number): z.ZodType<BlockSpec> {
  return z.strictObject({
    id: blockId,
    type: z.enum(BLOCK_TYPES),
    props: propsSchema.optional(),
    text,
    children: (depth >= MAX_CHILD_DEPTH
      ? z.array(z.never()).max(0)
      : z.array(z.lazy(() => blockSpec(depth + 1))).max(MAX_INSERT_BLOCKS)
    ).optional(),
  });
}

const position = z.union([
  z.strictObject({ after_block_id: blockId }),
  z.strictObject({ before_block_id: blockId }),
  z.strictObject({ at: z.enum(["start", "end"]) }),
]);
export type Position = z.infer<typeof position>;

/** Opaque, collab-generated inverse operations. Not part of the API-facing vocabulary. */
const restoreContent = z.strictObject({
  op: z.literal("restore"),
  kind: z.literal("content"),
  block_id: blockId,
  expected_content_fingerprint: fingerprint,
  data: z.string().min(1).max(MAX_BODY_BYTES),
});
const restoreSubtree = z.strictObject({
  op: z.literal("restore"),
  kind: z.literal("subtree"),
  block_id: blockId,
  /** Sibling the subtree follows; else the sibling it precedes; else the parent (null: root). */
  after_block_id: blockId.optional(),
  before_block_id: blockId.optional(),
  /** Parent block, or null for the document root. Used when there is no sibling anchor. */
  parent_block_id: blockId.nullable().optional(),
  data: z.string().min(1).max(MAX_BODY_BYTES),
});

export const docOpSchema: z.ZodType<DocOp> = z.union([
  z.strictObject({
    op: z.literal("insert_blocks"),
    position,
    blocks: z.array(blockSpec(1)).min(1).max(MAX_INSERT_BLOCKS),
  }),
  z.strictObject({
    op: z.literal("update_block"),
    block_id: blockId,
    expected_fingerprint: fingerprint,
    block: z.strictObject({
      type: z.enum(BLOCK_TYPES).optional(),
      props: propsSchema.optional(),
      text,
    }),
  }),
  z.strictObject({
    op: z.literal("delete_block"),
    block_id: blockId,
    expected_fingerprint: fingerprint,
  }),
  restoreContent,
  restoreSubtree,
]);

export type DocOp =
  | { op: "insert_blocks"; position: Position; blocks: BlockSpec[] }
  | {
      op: "update_block";
      block_id: string;
      expected_fingerprint: string;
      block: { type?: BlockType | undefined; props?: SpecProps | undefined; text: string };
    }
  | { op: "delete_block"; block_id: string; expected_fingerprint: string }
  | z.infer<typeof restoreContent>
  | z.infer<typeof restoreSubtree>;

const identity = {
  workspace_id: uuid,
  page_id: uuid,
  user_id: uuid,
};

export const snapshotRequestSchema = z.strictObject(identity);

export const applyRequestSchema = z.strictObject({
  ...identity,
  changeset_id: changesetId,
  source_revision: z.number().int().min(0).nullable().optional(),
  operations: z.array(docOpSchema).min(1).max(MAX_OPERATIONS),
});

export type ConflictReason = "missing" | "changed" | "anchor_missing" | "duplicate_id" | "invalid";

export interface Conflict {
  index: number;
  block_id: string;
  reason: ConflictReason;
}
