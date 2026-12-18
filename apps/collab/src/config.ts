import { z } from "zod";

/**
 * Environment configuration for the collaboration service.
 * Invalid configuration fails at startup; there are no silent fallbacks
 * beyond the documented defaults below.
 */
export const configSchema = z.object({
  COLLAB_HOST: z.string().min(1).default("127.0.0.1"),
  COLLAB_PORT: z.coerce.number().int().min(0).max(65535).default(1234),
  COLLAB_ENV: z.enum(["development", "test", "staging", "production"]).default("development"),
  LOG_LEVEL: z.enum(["debug", "info", "warn", "error"]).default("info"),
  /**
   * M1 only supports "disabled": every connection is rejected.
   * Supabase JWT verification arrives in M2 as an additional mode.
   */
  COLLAB_AUTH_MODE: z.enum(["disabled"]).default("disabled"),
});

export interface CollabConfig {
  host: string;
  port: number;
  env: "development" | "test" | "staging" | "production";
  logLevel: "debug" | "info" | "warn" | "error";
  authMode: "disabled";
}

export class ConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ConfigError";
  }
}

export function loadConfig(env: Record<string, string | undefined> = process.env): CollabConfig {
  const parsed = configSchema.safeParse(env);
  if (!parsed.success) {
    const details = parsed.error.issues
      .map((issue) => `${issue.path.join(".")}: ${issue.message}`)
      .join("; ");
    throw new ConfigError(`Invalid collab configuration: ${details}`);
  }
  const v = parsed.data;
  return {
    host: v.COLLAB_HOST,
    port: v.COLLAB_PORT,
    env: v.COLLAB_ENV,
    logLevel: v.LOG_LEVEL,
    authMode: v.COLLAB_AUTH_MODE,
  };
}
