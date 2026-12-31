import { z } from "zod";

import { askGraphSchema } from "./graph-schemas";
import { paginatedSchema } from "./schemas";

// Response shapes from docs/architecture/m3-integration-contract.md section 7.
const id = z.guid();

export const conversationSummarySchema = z.object({
  id,
  title: z.string(),
  created_at: z.string(),
  updated_at: z.string(),
});
export type ConversationSummary = z.infer<typeof conversationSummarySchema>;
export const conversationPageSchema = paginatedSchema(conversationSummarySchema);

/**
 * Optional per-source retrieval explanation ("why this source"). Not part of the M3
 * citation; shown only when the server sends it.
 */
export const retrievalExplanationSchema = z
  .object({
    channel: z.string().optional(),
    channels: z.array(z.string()).optional(),
    rank: z.number().optional(),
    score: z.number().optional(),
    reason: z.string().optional(),
  })
  .loose();
export type RetrievalExplanation = z.infer<typeof retrievalExplanationSchema>;

export const citationSchema = z.object({
  ref: z.string(),
  ordinal: z.number(),
  page_id: id,
  block_id: id.nullable(),
  source_block_id: z.string().nullable(),
  source_revision: z.number(),
  page_title: z.string(),
  heading_path: z.array(z.string()),
  excerpt: z.string(),
  route: z.string(),
  available: z.boolean(),
  explanation: retrievalExplanationSchema.nullish(),
});
export type Citation = z.infer<typeof citationSchema>;

/**
 * A web page an answer used (`[W1]` markers). Optional everywhere: older servers never send
 * it. Invalid entries are dropped instead of failing the whole message.
 */
export const webSourceSchema = z.object({
  ref: z.string(),
  title: z.string().catch(""),
  url: z.string(),
  snippet: z.string().catch(""),
});
export type WebSource = z.infer<typeof webSourceSchema>;

/** A list of web sources that keeps the valid entries and drops the rest. */
export const webSourcesSchema = z.array(z.unknown()).transform((items) =>
  items.flatMap((item) => {
    const parsed = webSourceSchema.safeParse(item);
    return parsed.success ? [parsed.data] : [];
  }),
);

export const conversationActionSchema = z.discriminatedUnion("type", [
  z.object({ type: z.literal("capture"), page_id: id, title: z.string() }),
  z.object({ type: z.literal("task"), run_id: id, title: z.string() }),
]);
export type ConversationAction = z.infer<typeof conversationActionSchema>;

export const confidenceSchema = z.enum(["high", "medium", "low", "none"]);
export type Confidence = z.infer<typeof confidenceSchema>;

export const messageStatusSchema = z.enum([
  "pending",
  "streaming",
  "completed",
  "failed",
  "cancelled",
]);
export type MessageStatus = z.infer<typeof messageStatusSchema>;

export const messageSchema = z.object({
  id,
  role: z.enum(["user", "assistant"]),
  content: z.string(),
  status: messageStatusSchema,
  error_code: z.string().nullable(),
  created_at: z.string(),
  completed_at: z.string().nullable(),
  citations: z.array(citationSchema),
  metadata: z
    .object({
      confidence: confidenceSchema.optional(),
      insufficient_evidence: z.boolean().optional(),
      rejected_citations: z.number().optional(),
      retrieval: z.object({ candidates: z.number(), evidence: z.number() }).partial().optional(),
      // M7: stored graph context of a graph-aware answer, when the server keeps it.
      graph: askGraphSchema.nullish().catch(null),
      // V0/V1 hybrid answering: "workspace" (cites the user's pages) or "general" (the
      // model's own knowledge; nothing from the workspace was used). Absent on older answers.
      answer_mode: z.enum(["workspace", "general"]).optional().catch(undefined),
      // V0/V1: an assistant line recording something the composer did.
      kind: z.literal("action").optional().catch(undefined),
      action: conversationActionSchema.optional().catch(undefined),
      // M10: on a user message, what speech recognition heard before the user corrected it.
      original_text: z.string().optional().catch(undefined),
      // Web search: the web pages behind `[W1]` markers, when the answer searched the web.
      web_sources: webSourcesSchema.optional().catch(undefined),
    })
    .nullish()
    .transform((value) => value ?? {}),
});
export type Message = z.infer<typeof messageSchema>;

export const conversationDetailSchema = z.object({
  conversation: conversationSummarySchema,
  messages: z.array(messageSchema),
});
export type ConversationDetail = z.infer<typeof conversationDetailSchema>;

export const askStageSchema = z.enum(["retrieving", "reranking", "generating"]);
export type AskStage = z.infer<typeof askStageSchema>;

/** Parsed `data` payloads of the SSE events. */
export const askEventSchemas = {
  conversation: z.object({
    conversation_id: id,
    user_message_id: id,
    assistant_message_id: id,
  }),
  status: z.object({ stage: askStageSchema }),
  retrieval: z.object({ candidates: z.number(), evidence: z.number() }),
  delta: z.object({ text: z.string() }),
  graph: askGraphSchema,
  done: z.object({
    message: messageSchema,
    // Web search: may arrive beside the message instead of (or as well as) in its metadata.
    web_sources: webSourcesSchema.optional().catch(undefined),
  }),
  error: z.object({ code: z.string(), message: z.string().optional() }),
} as const;

export type AskEvent =
  | { type: "conversation"; data: z.infer<typeof askEventSchemas.conversation> }
  | { type: "status"; data: z.infer<typeof askEventSchemas.status> }
  | { type: "retrieval"; data: z.infer<typeof askEventSchemas.retrieval> }
  | { type: "delta"; data: z.infer<typeof askEventSchemas.delta> }
  | { type: "graph"; data: z.infer<typeof askEventSchemas.graph> }
  | { type: "done"; data: z.infer<typeof askEventSchemas.done> }
  | { type: "error"; data: z.infer<typeof askEventSchemas.error> };

export const conversationActionResultSchema = z.object({
  conversation_id: id,
  user_message: messageSchema,
  assistant_message: messageSchema,
});
export type ConversationActionResult = z.infer<typeof conversationActionResultSchema>;
