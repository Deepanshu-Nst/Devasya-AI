import { z } from "zod";

/**
 * Environment configuration for the collaboration service.
 * Invalid configuration fails at startup; there are no silent fallbacks
 * beyond the documented defaults below.
 */
const csv = (value: string): string[] =>
  value
    .split(",")
    .map((part) => part.trim())
    .filter((part) => part.length > 0);

const optionalString = z
  .string()
  .optional()
  .transform((v) => (v === undefined || v.trim() === "" ? undefined : v.trim()));

const positiveInt = (def: number): z.ZodDefault<z.ZodCoercedNumber> =>
  z.coerce.number().int().min(1).default(def);

export const configSchema = z.object({
  COLLAB_HOST: z.string().min(1).default("127.0.0.1"),
  COLLAB_PORT: z.coerce.number().int().min(0).max(65535).default(1234),
  COLLAB_ENV: z.enum(["development", "test", "staging", "production"]).default("development"),
  LOG_LEVEL: z.enum(["debug", "info", "warn", "error"]).default("info"),
  /**
   * "disabled" rejects every connection. "supabase" verifies Supabase JWTs and
   * authorises against Postgres. When unset: "supabase" if SUPABASE_URL is set,
   * otherwise "disabled".
   */
  COLLAB_AUTH_MODE: z.enum(["disabled", "supabase"]).optional(),
  SUPABASE_URL: optionalString,
  SUPABASE_JWT_ISSUER: optionalString,
  SUPABASE_JWKS_URL: optionalString,
  SUPABASE_JWT_AUDIENCE: z.string().min(1).default("authenticated"),
  SUPABASE_JWT_ALGORITHMS: z.string().default("ES256,RS256"),
  /** Server-only HS256 opt-in. Never the default. */
  SUPABASE_JWT_LEGACY_SECRET: optionalString,
  COLLAB_DATABASE_URL: optionalString,
  COLLAB_ALLOWED_ORIGINS: z.string().default("http://localhost:3000"),
  COLLAB_SENTRY_DSN: optionalString,
  /** Hocuspocus store debounce (ms) and the maximum delay before a store runs. */
  COLLAB_STORE_DEBOUNCE_MS: positiveInt(2000),
  COLLAB_STORE_MAX_DEBOUNCE_MS: positiveInt(10000),
  COLLAB_DB_POOL_MAX: positiveInt(10),
  /** Interval of the periodic re-authorisation sweep over all live connections (ms). */
  COLLAB_AUTHZ_RECHECK_MS: positiveInt(30000),
  /** Connections whose last successful authorisation is older than this are closed (ms). */
  COLLAB_AUTHZ_MAX_STALENESS_MS: positiveInt(60000),
  /** LISTEN devasya_access. Default: enabled in supabase mode. */
  COLLAB_LISTENER_ENABLED: z.enum(["true", "false"]).optional(),
  /**
   * HS256 secret shared with the API for the internal document service
   * (`/internal/v1/documents/*`). Unset: those routes answer 404. Never logged.
   */
  COLLAB_INTERNAL_SECRET: optionalString,
});

export const MIN_INTERNAL_SECRET_LENGTH = 32;

const ASYMMETRIC = [
  "ES256",
  "ES384",
  "ES512",
  "RS256",
  "RS384",
  "RS512",
  "PS256",
  "PS384",
  "PS512",
];

export interface SupabaseConfig {
  url: string;
  issuer: string;
  jwksUrl: string;
  audience: string;
  algorithms: string[];
  legacySecret: string | undefined;
}

export interface CollabConfig {
  host: string;
  port: number;
  env: "development" | "test" | "staging" | "production";
  logLevel: "debug" | "info" | "warn" | "error";
  authMode: "disabled" | "supabase";
  supabase: SupabaseConfig | null;
  databaseUrl: string | undefined;
  allowedOrigins: string[];
  sentryDsn: string | undefined;
  storeDebounceMs: number;
  storeMaxDebounceMs: number;
  dbPoolMax: number;
  authzRecheckMs: number;
  authzMaxStalenessMs: number;
  listenerEnabled: boolean;
  /** Secret of the internal document service; undefined disables it. Never log this. */
  internalSecret: string | undefined;
}

export class ConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ConfigError";
  }
}

function isHttps(url: string): boolean {
  try {
    return new URL(url).protocol === "https:";
  } catch {
    return false;
  }
}

function isUrl(url: string): boolean {
  try {
    new URL(url);
    return true;
  } catch {
    return false;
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
  const problems: string[] = [];
  const authMode = v.COLLAB_AUTH_MODE ?? (v.SUPABASE_URL === undefined ? "disabled" : "supabase");
  const allowedOrigins = csv(v.COLLAB_ALLOWED_ORIGINS);
  const algorithms = csv(v.SUPABASE_JWT_ALGORITHMS);

  let supabase: SupabaseConfig | null = null;
  if (authMode === "supabase") {
    if (v.SUPABASE_URL === undefined || !isUrl(v.SUPABASE_URL)) {
      problems.push("SUPABASE_URL: a valid URL is required when COLLAB_AUTH_MODE=supabase");
    } else {
      const base = v.SUPABASE_URL.replace(/\/+$/, "");
      supabase = {
        url: base,
        issuer: v.SUPABASE_JWT_ISSUER ?? `${base}/auth/v1`,
        jwksUrl: v.SUPABASE_JWKS_URL ?? `${base}/auth/v1/.well-known/jwks.json`,
        audience: v.SUPABASE_JWT_AUDIENCE,
        algorithms,
        legacySecret: v.SUPABASE_JWT_LEGACY_SECRET,
      };
    }
    if (algorithms.length === 0) {
      problems.push("SUPABASE_JWT_ALGORITHMS: at least one algorithm is required");
    }
    for (const alg of algorithms) {
      if (!ASYMMETRIC.includes(alg) && alg !== "HS256") {
        problems.push(`SUPABASE_JWT_ALGORITHMS: unsupported algorithm ${alg}`);
      }
      if (alg === "HS256" && v.SUPABASE_JWT_LEGACY_SECRET === undefined) {
        problems.push("SUPABASE_JWT_ALGORITHMS: HS256 requires SUPABASE_JWT_LEGACY_SECRET");
      }
    }
    if (v.COLLAB_DATABASE_URL === undefined) {
      problems.push("COLLAB_DATABASE_URL: required when COLLAB_AUTH_MODE=supabase");
    }
  }
  if (allowedOrigins.length === 0 || allowedOrigins.some((o) => !isUrl(o) || o.endsWith("/"))) {
    problems.push("COLLAB_ALLOWED_ORIGINS: comma-separated origins without a trailing slash");
  }
  if (v.COLLAB_STORE_MAX_DEBOUNCE_MS < v.COLLAB_STORE_DEBOUNCE_MS) {
    problems.push("COLLAB_STORE_MAX_DEBOUNCE_MS: must be >= COLLAB_STORE_DEBOUNCE_MS");
  }
  if (v.COLLAB_AUTHZ_MAX_STALENESS_MS < v.COLLAB_AUTHZ_RECHECK_MS) {
    problems.push("COLLAB_AUTHZ_MAX_STALENESS_MS: must be >= COLLAB_AUTHZ_RECHECK_MS");
  }
  const listenerEnabled = (v.COLLAB_LISTENER_ENABLED ?? String(authMode === "supabase")) === "true";
  if (listenerEnabled && v.COLLAB_DATABASE_URL === undefined) {
    problems.push("COLLAB_DATABASE_URL: required when the access listener is enabled");
  }
  if (v.COLLAB_ENV === "production") {
    if (!listenerEnabled)
      problems.push("COLLAB_LISTENER_ENABLED: production requires the listener");
    if (authMode !== "supabase") problems.push("COLLAB_AUTH_MODE: production requires supabase");
    if (v.SUPABASE_URL !== undefined && !isHttps(v.SUPABASE_URL)) {
      problems.push("SUPABASE_URL: production requires https");
    }
    if (allowedOrigins.some((o) => !isHttps(o))) {
      problems.push("COLLAB_ALLOWED_ORIGINS: production requires https origins");
    }
    if (v.COLLAB_DATABASE_URL === undefined) {
      problems.push("COLLAB_DATABASE_URL: required in production");
    }
  }
  if (v.COLLAB_INTERNAL_SECRET !== undefined) {
    if (v.COLLAB_INTERNAL_SECRET.length < MIN_INTERNAL_SECRET_LENGTH) {
      problems.push(
        `COLLAB_INTERNAL_SECRET: at least ${String(MIN_INTERNAL_SECRET_LENGTH)} characters when set`,
      );
    }
    if (v.COLLAB_DATABASE_URL === undefined) {
      problems.push("COLLAB_DATABASE_URL: required when COLLAB_INTERNAL_SECRET is set");
    }
  }
  if (problems.length > 0) {
    throw new ConfigError(`Invalid collab configuration: ${problems.join("; ")}`);
  }

  return {
    host: v.COLLAB_HOST,
    port: v.COLLAB_PORT,
    env: v.COLLAB_ENV,
    logLevel: v.LOG_LEVEL,
    authMode,
    supabase,
    databaseUrl: v.COLLAB_DATABASE_URL,
    allowedOrigins,
    sentryDsn: v.COLLAB_SENTRY_DSN,
    storeDebounceMs: v.COLLAB_STORE_DEBOUNCE_MS,
    storeMaxDebounceMs: v.COLLAB_STORE_MAX_DEBOUNCE_MS,
    dbPoolMax: v.COLLAB_DB_POOL_MAX,
    authzRecheckMs: v.COLLAB_AUTHZ_RECHECK_MS,
    authzMaxStalenessMs: v.COLLAB_AUTHZ_MAX_STALENESS_MS,
    listenerEnabled,
    internalSecret: v.COLLAB_INTERNAL_SECRET,
  };
}
