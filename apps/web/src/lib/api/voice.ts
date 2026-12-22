import { api } from "./client";
import {
  voiceConfigSchema,
  voiceSessionSchema,
  type VoiceConfig,
  type VoiceMode,
  type VoiceSessionTicket,
} from "./voice-schemas";

export function getVoiceConfig(workspaceId: string, signal?: AbortSignal): Promise<VoiceConfig> {
  return api.request({
    path: `/workspaces/${workspaceId}/voice/config`,
    schema: voiceConfigSchema,
    signal,
  });
}

/** Creates a session and a single-use WebSocket ticket (valid for a few seconds). */
export function createVoiceSession(
  workspaceId: string,
  body: { mode: VoiceMode; conversationId?: string | null },
  signal?: AbortSignal,
): Promise<VoiceSessionTicket> {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/voice/sessions`,
    body: {
      mode: body.mode,
      ...(body.conversationId ? { conversation_id: body.conversationId } : {}),
    },
    schema: voiceSessionSchema,
    signal,
  });
}
