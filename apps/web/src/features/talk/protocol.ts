import { z } from "zod";

import { citationSchema, type Citation } from "@/lib/api/ask-schemas";

// Server -> client text messages (contract section 7).
const turnId = z.number().int().nonnegative();

export const serverMessageSchema = z.discriminatedUnion("type", [
  z.object({ type: z.literal("ready"), session_id: z.string() }),
  z.object({ type: z.literal("vad"), state: z.enum(["speech_start", "speech_end"]) }),
  z.object({ type: z.literal("transcript.partial"), utterance_id: z.string(), text: z.string() }),
  z.object({ type: z.literal("transcript.final"), utterance_id: z.string(), text: z.string() }),
  z.object({
    type: z.literal("turn.started"),
    turn_id: turnId,
    mode: z.enum(["ask", "delegate"]),
    utterance_id: z.string(),
  }),
  z.object({ type: z.literal("answer.delta"), turn_id: turnId, text: z.string() }),
  z.object({
    type: z.literal("answer.done"),
    turn_id: turnId,
    message_id: z.string().nullish(),
    conversation_id: z.string().nullish(),
    text: z.string(),
    citations: z.array(z.unknown()).default([]),
  }),
  z.object({
    type: z.literal("agent.run"),
    turn_id: turnId,
    run_id: z.string(),
    status: z.string(),
  }),
  z.object({
    type: z.literal("agent.event"),
    run_id: z.string(),
    event_type: z.string(),
    payload: z.record(z.string(), z.unknown()).default({}),
  }),
  z.object({
    type: z.literal("changeset.pending"),
    changeset_id: z.string(),
    summary: z.string(),
    spoken_summary: z.string(),
    confirmation_id: z.string(),
  }),
  z.object({ type: z.literal("changeset.decided"), changeset_id: z.string(), status: z.string() }),
  z.object({ type: z.literal("tts.start"), turn_id: turnId }),
  z.object({ type: z.literal("tts.end"), turn_id: turnId }),
  z.object({ type: z.literal("turn.interrupted"), turn_id: turnId, reason: z.string() }),
  z.object({ type: z.literal("turn.done"), turn_id: turnId }),
  z.object({
    type: z.literal("error"),
    code: z.string(),
    message: z.string(),
    retryable: z.boolean().default(false),
  }),
  z.object({ type: z.literal("session.ended"), reason: z.string() }),
  z.object({ type: z.literal("pong") }),
]);
export type ServerMessage = z.infer<typeof serverMessageSchema>;

/** Parses one text frame; unknown or malformed messages are ignored (null). */
export function parseServerMessage(raw: string): ServerMessage | null {
  let json: unknown;
  try {
    json = JSON.parse(raw);
  } catch {
    return null;
  }
  const parsed = serverMessageSchema.safeParse(json);
  return parsed.success ? parsed.data : null;
}

export function validCitations(values: readonly unknown[]): Citation[] {
  const out: Citation[] = [];
  for (const value of values) {
    const parsed = citationSchema.safeParse(value);
    if (parsed.success) out.push(parsed.data);
  }
  return out;
}

/**
 * What the chat did with a routed voice turn; the server speaks a fixed sentence for it.
 * "cancelled": the user cancelled a spoken save or task before it ran. "confirm_on_screen"
 * is a prompt, not an outcome: the utterance can still be acknowledged afterwards.
 */
export type VoiceAckOutcome =
  "saved" | "task_started" | "failed" | "cancelled" | "confirm_on_screen";

// Client -> server text messages.
export type ClientMessage =
  | { type: "auth"; ticket: string }
  | {
      type: "config";
      hands_free: boolean;
      voice?: string;
      mode?: "ask" | "delegate";
      /** The client routes every final transcript itself (the chat composer). */
      client_routing?: boolean;
    }
  | { type: "mute" }
  | { type: "unmute" }
  | { type: "turn.submit"; utterance_id: string; text: string; mode: "ask" | "delegate" }
  | { type: "turn.ack"; utterance_id: string; outcome: VoiceAckOutcome }
  | { type: "interrupt" }
  | { type: "cancel" }
  | { type: "approve"; changeset_id: string; confirmation_id: string }
  | { type: "reject"; changeset_id: string; confirmation_id: string }
  | { type: "ping" }
  | { type: "end" };
