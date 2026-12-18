import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, fetchHealth, healthUrl } from "./health";

const OK_BODY = {
  status: "ok",
  service: "devasya-api",
  version: "0.1.0",
  environment: "development",
};

function stubFetch(impl: () => Promise<Response>) {
  vi.stubGlobal("fetch", vi.fn(impl));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("healthUrl", () => {
  it("joins without duplicate slashes", () => {
    expect(healthUrl("http://localhost:8000/")).toBe("http://localhost:8000/api/v1/health");
  });
});

describe("fetchHealth", () => {
  it("returns the validated body", async () => {
    stubFetch(async () => Response.json(OK_BODY));
    await expect(fetchHealth("http://api.test")).resolves.toEqual(OK_BODY);
  });

  it("throws a network ApiError when fetch rejects", async () => {
    stubFetch(async () => {
      throw new TypeError("failed");
    });
    await expect(fetchHealth("http://api.test")).rejects.toMatchObject({ kind: "network" });
  });

  it("throws an http ApiError on non-2xx", async () => {
    stubFetch(async () => new Response("no", { status: 503 }));
    await expect(fetchHealth("http://api.test")).rejects.toMatchObject({ kind: "http" });
  });

  it("throws invalid-response when the shape is wrong", async () => {
    stubFetch(async () => Response.json({ status: "ok" }));
    const error = await fetchHealth("http://api.test").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ kind: "invalid-response" });
  });
});
