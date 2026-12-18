import { describe, expect, it } from "vitest";
import { ConfigError, loadConfig } from "../src/config.js";

describe("loadConfig", () => {
  it("applies defaults", () => {
    expect(loadConfig({})).toEqual({
      host: "127.0.0.1",
      port: 1234,
      env: "development",
      logLevel: "info",
      authMode: "disabled",
    });
  });

  it("reads explicit values", () => {
    const cfg = loadConfig({
      COLLAB_HOST: "0.0.0.0",
      COLLAB_PORT: "4000",
      COLLAB_ENV: "production",
      LOG_LEVEL: "warn",
    });
    expect(cfg).toMatchObject({ host: "0.0.0.0", port: 4000, env: "production", logLevel: "warn" });
  });

  it.each([
    { COLLAB_PORT: "abc" },
    { COLLAB_PORT: "70000" },
    { COLLAB_ENV: "prod" },
    { LOG_LEVEL: "verbose" },
    { COLLAB_AUTH_MODE: "jwt" },
  ])("rejects invalid env %j", (env) => {
    expect(() => loadConfig(env)).toThrow(ConfigError);
  });
});
