import { describe, expect, it, vi } from "vitest";
import { z } from "zod";

import { apiUrl, createApiClient } from "./client";
import { ApiError } from "./errors";

const schema = z.object({ ok: z.boolean() });

function setup(responses: Array<Response | Error>) {
  const fetchImpl = vi.fn(async () => {
    const next = responses.shift();
    if (!next) throw new Error("unexpected extra request");
    if (next instanceof Error) throw next;
    return next;
  });
  const getAccessToken = vi.fn(async () => "token-1");
  const refreshAccessToken = vi.fn(async (): Promise<string | null> => "token-2");
  const onAuthFailure = vi.fn();
  const client = createApiClient({
    baseUrl: "http://api.test/",
    getAccessToken,
    refreshAccessToken,
    onAuthFailure,
    fetchImpl: fetchImpl as unknown as typeof fetch,
  });
  return { client, fetchImpl, getAccessToken, refreshAccessToken, onAuthFailure };
}

const errorBody = (status: number, code: string) =>
  Response.json({ error: { code, message: `msg ${code}`, request_id: "req-1" } }, { status });

describe("apiUrl", () => {
  it("builds /api/v1 URLs and skips empty query values", () => {
    expect(
      apiUrl("http://api.test/", "/pages", { limit: 10, cursor: null, parent_id: undefined }),
    ).toBe("http://api.test/api/v1/pages?limit=10");
  });
});

describe("api client", () => {
  it("sends the bearer token per request and validates the response", async () => {
    const { client, fetchImpl, getAccessToken } = setup([Response.json({ ok: true })]);
    await expect(client.request({ path: "/x", schema })).resolves.toEqual({ ok: true });
    await expect(getAccessToken).toHaveBeenCalledTimes(1);
    const [, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer token-1");
  });

  it("serialises JSON bodies and supports 204 with a null schema", async () => {
    const { client, fetchImpl } = setup([new Response(null, { status: 204 })]);
    await expect(
      client.request({ method: "PATCH", path: "/x", body: { title: "t" }, schema: null }),
    ).resolves.toBeUndefined();
    const [, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.body).toBe('{"title":"t"}');
  });

  it("sends a raw body with its own Content-Type", async () => {
    const { client, fetchImpl } = setup([Response.json({ ok: true })]);
    const file = new Blob(["%PDF-1.4"], { type: "application/pdf" });
    await client.request({
      method: "POST",
      path: "/upload",
      rawBody: { data: file, contentType: "application/pdf" },
      schema,
    });
    const [, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.body).toBe(file);
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/pdf");
  });

  it.each([
    [403, "forbidden", "forbidden"],
    [404, "not_found", "not-found"],
    [409, "page_hierarchy_cycle", "conflict"],
    [422, "validation_error", "validation"],
    [500, "internal", "http"],
  ])("maps HTTP %i to kind %s", async (status, code, kind) => {
    const { client } = setup([errorBody(status, code)]);
    const error = await client.request({ path: "/x", schema }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ kind, status, code, requestId: "req-1" });
  });

  it("falls back to a generic message for non-JSON error bodies", async () => {
    const { client } = setup([new Response("boom", { status: 404 })]);
    await expect(client.request({ path: "/x", schema })).rejects.toMatchObject({
      kind: "not-found",
      message: "API responded with HTTP 404",
    });
  });

  it("refreshes once on 401 and retries with the new token", async () => {
    const { client, fetchImpl, refreshAccessToken, onAuthFailure } = setup([
      errorBody(401, "token_expired"),
      Response.json({ ok: true }),
    ]);
    await expect(client.request({ path: "/x", schema })).resolves.toEqual({ ok: true });
    expect(refreshAccessToken).toHaveBeenCalledTimes(1);
    expect(onAuthFailure).not.toHaveBeenCalled();
    const [, retry] = fetchImpl.mock.calls[1] as unknown as [string, RequestInit];
    expect((retry.headers as Record<string, string>).Authorization).toBe("Bearer token-2");
  });

  it("signs the user out after a second 401", async () => {
    const { client, refreshAccessToken, onAuthFailure } = setup([
      errorBody(401, "invalid_token"),
      errorBody(401, "invalid_token"),
    ]);
    await expect(client.request({ path: "/x", schema })).rejects.toMatchObject({
      kind: "unauthorized",
      status: 401,
    });
    expect(refreshAccessToken).toHaveBeenCalledTimes(1);
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
  });

  it("signs the user out when the refresh itself fails", async () => {
    const { client, refreshAccessToken, onAuthFailure, fetchImpl } = setup([
      errorBody(401, "invalid_token"),
    ]);
    refreshAccessToken.mockResolvedValueOnce(null);
    await expect(client.request({ path: "/x", schema })).rejects.toMatchObject({
      kind: "unauthorized",
    });
    expect(onAuthFailure).toHaveBeenCalledTimes(1);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
  });

  it("reports a zod validation failure as invalid-response", async () => {
    const { client } = setup([Response.json({ ok: "yes" })]);
    await expect(client.request({ path: "/x", schema })).rejects.toMatchObject({
      kind: "invalid-response",
    });
  });

  it("reports non-JSON success bodies and network failures", async () => {
    const a = setup([new Response("<html>", { status: 200 })]);
    await expect(a.client.request({ path: "/x", schema })).rejects.toMatchObject({
      kind: "invalid-response",
    });
    const b = setup([new TypeError("failed to fetch")]);
    await expect(b.client.request({ path: "/x", schema })).rejects.toMatchObject({
      kind: "network",
    });
  });
});
