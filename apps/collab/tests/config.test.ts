import { describe, expect, it } from "vitest";
import { ConfigError, loadConfig } from "../src/config.js";

const SUPA = {
  SUPABASE_URL: "https://abc.supabase.co",
  COLLAB_DATABASE_URL: "postgres://u:p@localhost:5433/db",
};

describe("loadConfig", () => {
  it("applies defaults (auth disabled when SUPABASE_URL is unset)", () => {
    expect(loadConfig({})).toEqual({
      host: "127.0.0.1",
      port: 1234,
      env: "development",
      logLevel: "info",
      authMode: "disabled",
      supabase: null,
      databaseUrl: undefined,
      allowedOrigins: ["http://localhost:3000"],
      sentryDsn: undefined,
      storeDebounceMs: 2000,
      storeMaxDebounceMs: 10000,
      dbPoolMax: 10,
      authzRecheckMs: 30000,
      authzMaxStalenessMs: 60000,
      listenerEnabled: false,
      internalSecret: undefined,
    });
  });

  describe("internal document service", () => {
    const secret = "s".repeat(32);

    it("is disabled when COLLAB_INTERNAL_SECRET is unset or blank", () => {
      expect(loadConfig(SUPA).internalSecret).toBeUndefined();
      expect(loadConfig({ ...SUPA, COLLAB_INTERNAL_SECRET: "  " }).internalSecret).toBeUndefined();
    });

    it("accepts a secret of at least 32 characters", () => {
      expect(loadConfig({ ...SUPA, COLLAB_INTERNAL_SECRET: secret }).internalSecret).toBe(secret);
    });

    it("rejects a short secret without echoing it", () => {
      const short = "short-secret-value";
      let message = "";
      try {
        loadConfig({ ...SUPA, COLLAB_INTERNAL_SECRET: short });
      } catch (error) {
        message = error instanceof Error ? error.message : "";
      }
      expect(message).toContain("COLLAB_INTERNAL_SECRET");
      expect(message).not.toContain(short);
    });

    it("requires the database url", () => {
      expect(() =>
        loadConfig({ COLLAB_INTERNAL_SECRET: secret, COLLAB_AUTH_MODE: "disabled" }),
      ).toThrow(ConfigError);
    });
  });

  describe("live authorisation", () => {
    it("enables the listener by default in supabase mode and reads the intervals", () => {
      const cfg = loadConfig({
        ...SUPA,
        COLLAB_AUTHZ_RECHECK_MS: "5000",
        COLLAB_AUTHZ_MAX_STALENESS_MS: "20000",
      });
      expect(cfg.listenerEnabled).toBe(true);
      expect(cfg.authzRecheckMs).toBe(5000);
      expect(cfg.authzMaxStalenessMs).toBe(20000);
    });

    it("allows disabling the listener outside production", () => {
      expect(loadConfig({ ...SUPA, COLLAB_LISTENER_ENABLED: "false" }).listenerEnabled).toBe(false);
    });

    it.each([
      { COLLAB_AUTHZ_RECHECK_MS: "0" },
      { COLLAB_AUTHZ_MAX_STALENESS_MS: "abc" },
      { COLLAB_LISTENER_ENABLED: "maybe" },
      { COLLAB_AUTHZ_RECHECK_MS: "90000" },
    ])("rejects %j", (override) => {
      expect(() => loadConfig({ ...SUPA, ...override })).toThrow(ConfigError);
    });
  });

  it("defaults to supabase mode when SUPABASE_URL is set and derives issuer and JWKS", () => {
    const cfg = loadConfig({ ...SUPA, SUPABASE_URL: "http://127.0.0.1:54329/" });
    expect(cfg.authMode).toBe("supabase");
    expect(cfg.supabase).toEqual({
      url: "http://127.0.0.1:54329",
      issuer: "http://127.0.0.1:54329/auth/v1",
      jwksUrl: "http://127.0.0.1:54329/auth/v1/.well-known/jwks.json",
      audience: "authenticated",
      algorithms: ["ES256", "RS256"],
      legacySecret: undefined,
    });
  });

  it("honours explicit disabled mode even when SUPABASE_URL is set", () => {
    expect(loadConfig({ ...SUPA, COLLAB_AUTH_MODE: "disabled" }).authMode).toBe("disabled");
  });

  it("reads explicit values", () => {
    const cfg = loadConfig({
      COLLAB_HOST: "0.0.0.0",
      COLLAB_PORT: "4000",
      COLLAB_ENV: "production",
      LOG_LEVEL: "warn",
      ...SUPA,
      COLLAB_ALLOWED_ORIGINS: "https://a.example, https://b.example",
      COLLAB_SENTRY_DSN: "https://k@o.ingest.sentry.io/1",
    });
    expect(cfg).toMatchObject({
      host: "0.0.0.0",
      port: 4000,
      env: "production",
      logLevel: "warn",
      allowedOrigins: ["https://a.example", "https://b.example"],
    });
  });

  it.each([
    { COLLAB_PORT: "abc" },
    { COLLAB_PORT: "70000" },
    { COLLAB_ENV: "prod" },
    { LOG_LEVEL: "verbose" },
    { COLLAB_AUTH_MODE: "jwt" },
    { COLLAB_AUTH_MODE: "supabase" },
    { COLLAB_AUTH_MODE: "supabase", SUPABASE_URL: "https://x.co" },
    { ...SUPA, SUPABASE_JWT_ALGORITHMS: "none" },
    { ...SUPA, SUPABASE_JWT_ALGORITHMS: "ES256,HS256" },
    { COLLAB_ALLOWED_ORIGINS: "http://localhost:3000/" },
    { COLLAB_STORE_DEBOUNCE_MS: "500", COLLAB_STORE_MAX_DEBOUNCE_MS: "100" },
  ])("rejects invalid env %j", (env) => {
    expect(() => loadConfig(env)).toThrow(ConfigError);
  });

  it("allows HS256 only together with the legacy secret", () => {
    const cfg = loadConfig({
      ...SUPA,
      SUPABASE_JWT_ALGORITHMS: "ES256,HS256",
      SUPABASE_JWT_LEGACY_SECRET: "x".repeat(32),
    });
    expect(cfg.supabase?.algorithms).toEqual(["ES256", "HS256"]);
  });

  describe("production", () => {
    const prod = {
      COLLAB_ENV: "production",
      ...SUPA,
      COLLAB_ALLOWED_ORIGINS: "https://app.example",
    };

    it("accepts a complete production config", () => {
      expect(loadConfig(prod).authMode).toBe("supabase");
    });

    it.each([
      ["auth disabled", { COLLAB_AUTH_MODE: "disabled" }],
      ["http supabase url", { SUPABASE_URL: "http://abc.supabase.co" }],
      ["http origin", { COLLAB_ALLOWED_ORIGINS: "http://app.example" }],
      ["missing database url", { COLLAB_DATABASE_URL: "" }],
      ["listener disabled", { COLLAB_LISTENER_ENABLED: "false" }],
    ])("rejects %s", (_name, override) => {
      expect(() => loadConfig({ ...prod, ...override })).toThrow(ConfigError);
    });
  });
});
