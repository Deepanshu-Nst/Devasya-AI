import { z } from "zod";

import { api } from "./client";

/**
 * Which core capabilities this deployment can actually run (M9). The server derives every
 * flag from its configuration and live dependencies; the UI must not offer an action whose
 * capability is unavailable, and should show `reason` instead.
 */
export const capabilitySchema = z.object({
  available: z.boolean(),
  /** Short, user-facing explanation when unavailable (never contains secrets). */
  reason: z.string().nullable(),
  /** Machine-readable cause, e.g. "llm_not_configured". */
  code: z.string().nullable(),
  /** V0/V1: what an administrator must change (setting names). Settings → Advanced only. */
  setup: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
});
export type Capability = z.infer<typeof capabilitySchema>;

/**
 * Web search for answers. Optional: servers without it omit the key, and the UI then keeps
 * the toggle off and explains why.
 */
export const webSearchCapabilitySchema = z.object({
  available: z.boolean(),
  provider: z.string().nullish(),
  reason: z.string().nullish(),
});
export type WebSearchCapability = z.infer<typeof webSearchCapabilitySchema>;

export const capabilitiesSchema = z.object({
  ask: capabilitySchema,
  delegate: capabilitySchema,
  capture: capabilitySchema,
  voice: capabilitySchema,
  semantic_search: capabilitySchema,
  mcp_server: capabilitySchema,
  web_search: webSearchCapabilitySchema.optional().catch(undefined),
});
export type Capabilities = z.infer<typeof capabilitiesSchema>;
/** The core capabilities (each a `Capability`); optional extras like `web_search` are not. */
export type CapabilityName = Exclude<keyof Capabilities, "web_search">;

export function getCapabilities(workspaceId: string, signal?: AbortSignal): Promise<Capabilities> {
  return api.request({
    path: `/workspaces/${workspaceId}/capabilities`,
    schema: capabilitiesSchema,
    signal,
  });
}
