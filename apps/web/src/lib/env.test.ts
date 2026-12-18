import { describe, expect, it } from "vitest";

import { parseEnv } from "./env";

describe("parseEnv", () => {
  it("applies local defaults when nothing is set", () => {
    const env = parseEnv({});
    expect(env.NEXT_PUBLIC_API_BASE_URL).toBe("http://localhost:8000");
    expect(env.NEXT_PUBLIC_COLLAB_URL).toBe("ws://localhost:1234");
    expect(env.NEXT_PUBLIC_SUPABASE_URL).toBeUndefined();
    expect(env.NEXT_PUBLIC_SUPABASE_ANON_KEY).toBeUndefined();
  });

  it("treats empty strings as unset", () => {
    const env = parseEnv({ NEXT_PUBLIC_SUPABASE_URL: "", NEXT_PUBLIC_SUPABASE_ANON_KEY: "" });
    expect(env.NEXT_PUBLIC_SUPABASE_URL).toBeUndefined();
    expect(env.NEXT_PUBLIC_SUPABASE_ANON_KEY).toBeUndefined();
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
