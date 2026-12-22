import { describe, expect, it } from "vitest";

import { buildCsp, generateNonce } from "./csp";

const base = {
  nonce: "abc123",
  isDev: false,
  apiUrl: "https://api.devasya.test",
  collabUrl: "wss://collab.devasya.test",
  supabaseUrl: "https://proj.supabase.co",
  sentryDsn: "https://key@o1.ingest.sentry.io/42",
  siteUrl: "https://app.devasya.test",
};

describe("buildCsp", () => {
  it("builds a strict production policy", () => {
    const csp = buildCsp(base);
    expect(csp).toContain("script-src 'self' 'nonce-abc123' 'strict-dynamic'");
    expect(csp).not.toContain("unsafe-eval");
    expect(csp).toContain("object-src 'none'");
    expect(csp).toContain("base-uri 'self'");
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).toContain("form-action 'self' https://proj.supabase.co");
    expect(csp).toContain(
      "connect-src 'self' https://api.devasya.test wss://collab.devasya.test https://proj.supabase.co wss://api.devasya.test https://o1.ingest.sentry.io",
    );
    expect(csp).toContain("upgrade-insecure-requests");
    expect(csp).not.toContain("ws://localhost");
    expect(csp).not.toMatch(/script-src[^;]*unsafe-inline/);
  });

  it("allows eval and local websockets only in development", () => {
    const csp = buildCsp({ ...base, isDev: true, siteUrl: "http://localhost:3000" });
    expect(csp).toContain("'unsafe-eval'");
    expect(csp).toContain("ws://localhost:*");
    expect(csp).not.toContain("upgrade-insecure-requests");
  });

  it("allows the voice WebSocket on the API origin (wss for https, ws for http)", () => {
    expect(buildCsp(base)).toContain("wss://api.devasya.test");
    const local = buildCsp({
      ...base,
      apiUrl: "http://127.0.0.1:8000",
      siteUrl: "http://localhost:3000",
    });
    expect(local).toContain("ws://127.0.0.1:8000");
  });

  it("omits optional origins that are not configured", () => {
    const csp = buildCsp({ ...base, supabaseUrl: undefined, sentryDsn: undefined });
    expect(csp).toContain(
      "connect-src 'self' https://api.devasya.test wss://collab.devasya.test wss://api.devasya.test;",
    );
    expect(csp).toContain("form-action 'self';");
  });
});

describe("generateNonce", () => {
  it("is unique and base64", () => {
    const a = generateNonce();
    expect(a).toMatch(/^[A-Za-z0-9+/]{22}==$/);
    expect(generateNonce()).not.toBe(a);
  });
});
