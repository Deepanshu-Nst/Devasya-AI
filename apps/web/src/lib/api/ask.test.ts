import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/supabase/client", () => ({
  getBrowserSupabase: () => ({
    auth: {
      getSession: async () => ({ data: { session: { access_token: "t" } } }),
      refreshSession: async () => ({ data: { session: null } }),
    },
  }),
}));

import { askRequestBody, streamAsk } from "./ask";
import { askEventSchemas, messageSchema } from "./ask-schemas";
import { capabilitiesSchema } from "./capabilities";

const ID = "11111111-1111-4111-8111-111111111111";

function sseResponse(): Response {
  const message = {
    id: ID,
    role: "assistant",
    content: "Hi [W1]",
    status: "completed",
    error_code: null,
    created_at: "",
    completed_at: null,
    citations: [],
    metadata: {},
  };
  const body = `event: done\ndata: ${JSON.stringify({ message })}\n\n`;
  return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
}

const fetchMock = vi.fn<typeof fetch>();
beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

async function drain(input: Parameters<typeof streamAsk>[1]) {
  const events = [];
  for await (const event of streamAsk("w", input, new AbortController().signal)) events.push(event);
  return events;
}

function sentBodies() {
  return fetchMock.mock.calls.map(([, init]) => JSON.parse(String(init?.body)));
}

describe("askRequestBody", () => {
  it("leaves the default options out so older servers see the same body", () => {
    expect(
      askRequestBody({ question: "Q", mode: "auto", style: "default", webSearch: false }),
    ).toEqual({ question: "Q" });
  });

  it("sends mode, style and web_search with the backend names", () => {
    expect(
      askRequestBody({
        question: "Q",
        conversationId: ID,
        mode: "deep",
        style: "concise",
        webSearch: true,
      }),
    ).toEqual({
      question: "Q",
      conversation_id: ID,
      mode: "deep",
      style: "concise",
      web_search: true,
    });
  });
});

describe("streamAsk request", () => {
  it("posts the chosen options", async () => {
    fetchMock.mockResolvedValueOnce(sseResponse());
    await drain({ question: "Q", mode: "fast", style: "formal", webSearch: true });
    expect(sentBodies()).toEqual([
      { question: "Q", mode: "fast", style: "formal", web_search: true },
    ]);
  });

  it("asks again without mode and style when the server rejects them (422)", async () => {
    fetchMock
      .mockResolvedValueOnce(
        Response.json({ error: { code: "validation_error", message: "x" } }, { status: 422 }),
      )
      .mockResolvedValueOnce(sseResponse());
    const events = await drain({ question: "Q", mode: "deep", style: "explanatory" });
    expect(sentBodies()).toEqual([
      { question: "Q", mode: "deep", style: "explanatory" },
      { question: "Q" },
    ]);
    expect(events.map((e) => e.type)).toEqual(["done"]);
  });

  it("does not retry a 422 when no options were sent", async () => {
    fetchMock.mockResolvedValueOnce(
      Response.json({ error: { code: "validation_error", message: "x" } }, { status: 422 }),
    );
    await expect(drain({ question: "Q" })).rejects.toMatchObject({ status: 422 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("optional web search fields", () => {
  const base = {
    id: ID,
    role: "assistant",
    content: "x",
    status: "completed",
    error_code: null,
    created_at: "",
    completed_at: null,
    citations: [],
  };

  it("parses messages with and without web sources, dropping invalid entries", () => {
    expect(messageSchema.parse({ ...base, metadata: {} }).metadata.web_sources).toBeUndefined();
    const parsed = messageSchema.parse({
      ...base,
      metadata: {
        web_sources: [
          { ref: "W1", title: "A", url: "https://a.test", snippet: "s" },
          { ref: "W2" },
        ],
      },
    });
    expect(parsed.metadata.web_sources).toEqual([
      { ref: "W1", title: "A", url: "https://a.test", snippet: "s" },
    ]);
  });

  it("accepts web sources beside the final message", () => {
    const done = askEventSchemas.done.parse({
      message: { ...base, metadata: null },
      web_sources: [{ ref: "W1", title: "A", url: "https://a.test", snippet: "" }],
    });
    expect(done.web_sources).toHaveLength(1);
  });

  it("treats web_search capability as optional", () => {
    const cap = { available: true, reason: null, code: null };
    const core = {
      ask: cap,
      delegate: cap,
      capture: cap,
      voice: cap,
      semantic_search: cap,
      mcp_server: cap,
    };
    expect(capabilitiesSchema.parse(core).web_search).toBeUndefined();
    expect(
      capabilitiesSchema.parse({ ...core, web_search: { available: false, reason: "No key" } })
        .web_search,
    ).toEqual({ available: false, reason: "No key" });
  });
});
