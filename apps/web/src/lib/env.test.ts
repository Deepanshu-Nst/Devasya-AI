import { describe, expect, it } from "vitest";

import { parseEnv } from "./env";

describe("parseEnv", () => {
  it("applies local defaults when nothing is set", () => {
    const env = parseEnv({});
    expect(env.NEXT_PUBLIC_API_BASE_URL).toBe("http://localhost:8000");
    expect(env.NEXT_PUBLIC_COLLAB_URL).toBe("ws://localhost:1234");
    expect(env.NEXT_PUBLIC_SUPABASE_URL).toBeUndefined();
    expect(env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY).toBeUndefined();
  });

  it("defaults the site URL and leaves Sentry unset", () => {
    const env = parseEnv({});
    expect(env.NEXT_PUBLIC_SITE_URL).toBe("http://localhost:3000");
    expect(env.NEXT_PUBLIC_SENTRY_DSN).toBeUndefined();
    expect(env.NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE).toBeUndefined();
  });

  it("parses the Sentry sample rate and rejects out-of-range values", () => {
    expect(parseEnv({ NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE: "0.25" })).toMatchObject({
      NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE: 0.25,
    });
    expect(() => parseEnv({ NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE: "2" })).toThrow(/SAMPLE_RATE/);
    expect(parseEnv({ NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE: "" })).toMatchObject({
      NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE: undefined,
    });
  });

  it("rejects an invalid site URL", () => {
    expect(() => parseEnv({ NEXT_PUBLIC_SITE_URL: "nope" })).toThrow(/NEXT_PUBLIC_SITE_URL/);
  });

  it("treats empty strings as unset", () => {
    const env = parseEnv({
      NEXT_PUBLIC_SUPABASE_URL: "",
      NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: "",
    });
    expect(env.NEXT_PUBLIC_SUPABASE_URL).toBeUndefined();
    expect(env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY).toBeUndefined();
  });

  it("accepts valid overrides", () => {
    const env = parseEnv({
      NEXT_PUBLIC_API_BASE_URL: "https://api.example.com",
      NEXT_PUBLIC_COLLAB_URL: "wss://collab.example.com",
    });
    expect(env.NEXT_PUBLIC_API_BASE_URL).toBe("https://api.example.com");
    expect(env.NEXT_PUBLIC_COLLAB_URL).toBe("wss://collab.example.com");
  });

  it("rejects an invalid API URL with a readable error", () => {
    expect(() => parseEnv({ NEXT_PUBLIC_API_BASE_URL: "not a url" })).toThrow(
      /NEXT_PUBLIC_API_BASE_URL/,
    );
  });

  it("rejects a non-websocket collab URL", () => {
    expect(() => parseEnv({ NEXT_PUBLIC_COLLAB_URL: "http://localhost:1234" })).toThrow(
      /NEXT_PUBLIC_COLLAB_URL/,
    );
  });
});
