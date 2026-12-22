import { z } from "zod";

// Response shapes from docs/architecture/m4-m5-integration-contract.md section 7.

export const voiceConfigSchema = z.object({
  available: z.boolean(),
  asr: z
    .object({
      provider: z.string(),
      model: z.string(),
      streaming_partials: z.boolean(),
      fake: z.boolean().optional(),
    })
    .nullable(),
  tts: z
    .object({
      provider: z.string(),
      voices: z.array(z.string()),
      sample_rate: z.number().int().positive(),
      fake: z.boolean().optional(),
    })
    .nullable(),
  vad: z.string().optional(),
  missing: z.array(z.string()),
});
export type VoiceConfig = z.infer<typeof voiceConfigSchema>;

export const voiceSessionSchema = z.object({
  session_id: z.guid(),
  ticket: z.string().min(1),
  ws_url: z.string().min(1),
  expires_at: z.string(),
  audio_in: z.object({
    encoding: z.string(),
    sample_rate: z.number().int().positive(),
    channels: z.number().int().positive(),
    frame_ms: z.number().int().positive(),
  }),
  audio_out: z.object({
    encoding: z.string(),
    sample_rate: z.number().int().positive(),
    channels: z.number().int().positive(),
  }),
});
export type VoiceSessionTicket = z.infer<typeof voiceSessionSchema>;

export type VoiceMode = "ask" | "delegate";
