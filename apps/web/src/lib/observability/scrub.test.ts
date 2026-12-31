import type { Breadcrumb, ErrorEvent } from "@sentry/nextjs";
import { describe, expect, it } from "vitest";

import { buildSentryOptions, resolveTracesSampleRate } from "./sentry-options";
import { scrubBreadcrumb, scrubEvent, scrubString, scrubUrl } from "./scrub";

/** Built at runtime so no JWT-looking literal is committed. */
const fakeJwt = ["eyJhbGciOiJFUzI1NiJ9", "eyJzdWIiOiJ4In0", "c2lnbmF0dXJl"].join(".");

describe("scrubUrl", () => {
  it("filters sensitive query parameters and keeps the rest", () => {
    expect(scrubUrl("/auth/callback?code=abc123&next=%2Finbox&state=zzz")).toBe(
      "/auth/callback?code=[Filtered]&next=%2Finbox&state=[Filtered]",
    );
  });
  it("drops credential fragments", () => {
    expect(scrubUrl("/x#access_token=abc&type=bearer")).toBe("/x");
    expect(scrubUrl("/x#section")).toBe("/x#section");
  });
  it("leaves URLs without a query alone", () => {
    expect(scrubUrl("https://app.test/pages/1")).toBe("https://app.test/pages/1");
  });
});

describe("scrubString", () => {
  it("filters bearer tokens and JWTs", () => {
    expect(scrubString(`failed with Bearer ${fakeJwt}`)).toBe("failed with Bearer [Filtered]");
    expect(scrubString(`token ${fakeJwt} end`)).toBe("token [Filtered] end");
  });
});

describe("scrubEvent", () => {
  it("removes credentials, cookies, bodies, PII and editor content", () => {
    const event = {
      request: {
        url: "https://app.test/auth/callback?code=secret",
        query_string: "code=secret&next=%2Fpages",
        headers: { Authorization: `Bearer ${fakeJwt}`, Cookie: "sb=1", Accept: "x" },
        cookies: { sb: "1" },
        data: { blocks: ["private text"] },
      },
      user: { id: "u1", email: "a@b.test", ip_address: "1.2.3.4" },
      extra: { access_token: "t", note: "ok", document: "private", nested: { content: "private" } },
      exception: { values: [{ value: `boom ${fakeJwt}` }] },
      breadcrumbs: [
        { category: "console", message: "typed secret text" },
        { category: "fetch", data: { url: "/api?token=1", headers: { authorization: "x" } } },
      ],
    } as unknown as ErrorEvent;

    const out = scrubEvent(event);
    expect(out.request?.url).toBe("https://app.test/auth/callback?code=[Filtered]");
    expect(out.request?.query_string).toBe("code=[Filtered]&next=%2Fpages");
    expect(out.request?.headers).toEqual({
      Authorization: "[Filtered]",
      Cookie: "[Filtered]",
      Accept: "x",
    });
    expect(out.request?.cookies).toBeUndefined();
    expect(out.request?.data).toBeUndefined();
    expect(out.user).toEqual({ id: "u1" });
    expect(out.extra).toEqual({
      access_token: "[Filtered]",
      note: "ok",
      document: "[Filtered]",
      nested: { content: "[Filtered]" },
    });
    expect(out.exception?.values?.[0]?.value).toBe("boom [Filtered]");
    expect(out.breadcrumbs).toHaveLength(1);
    expect(JSON.stringify(out)).not.toContain(fakeJwt);
  });
});

describe("scrubBreadcrumb", () => {
  it("drops console and input crumbs and scrubs navigation URLs", () => {
    expect(scrubBreadcrumb({ category: "ui.input", message: "abc" } as Breadcrumb)).toBeNull();
    const crumb = scrubBreadcrumb({
      category: "navigation",
      data: { from: "/a?code=1", to: "/b?q=2" },
    } as Breadcrumb);
    expect(crumb?.data).toEqual({ from: "/a?code=[Filtered]", to: "/b?q=2" });
  });
});

describe("buildSentryOptions", () => {
  const base = {
    dsn: undefined,
    environment: undefined,
    release: undefined,
    tracesSampleRate: undefined,
    nodeEnv: "production",
  };
  it("is disabled without a DSN and never sends default PII", () => {
    const options = buildSentryOptions(base);
    expect(options.enabled).toBe(false);
    expect(options.sendDefaultPii).toBe(false);
  });
  it("is enabled with a DSN and tags environment and release", () => {
    const options = buildSentryOptions({
      ...base,
      dsn: "https://k@o1.ingest.sentry.io/1",
      environment: "staging",
      release: "web@1",
    });
    expect(options).toMatchObject({ enabled: true, environment: "staging", release: "web@1" });
  });
  it("defaults the trace sample rate by environment", () => {
    expect(resolveTracesSampleRate(base)).toBe(0.1);
    expect(resolveTracesSampleRate({ ...base, nodeEnv: "development" })).toBe(0);
    expect(resolveTracesSampleRate({ ...base, tracesSampleRate: 0.5 })).toBe(0.5);
  });
});

describe("voice privacy", () => {
  it("drops WebSocket/voice breadcrumbs and redacts ticket, transcript and audio keys", () => {
    expect(scrubBreadcrumb({ category: "websocket", message: "binary frame" })).toBeNull();
    expect(scrubBreadcrumb({ category: "voice.session" })).toBeNull();
    const crumb = scrubBreadcrumb({
      category: "fetch",
      data: { url: "/x", ticket: "t", transcript: "secret words", audio: "AAAA" },
    });
    expect(crumb?.data).toMatchObject({
      ticket: "[Filtered]",
      transcript: "[Filtered]",
      audio: "[Filtered]",
    });
  });
});
