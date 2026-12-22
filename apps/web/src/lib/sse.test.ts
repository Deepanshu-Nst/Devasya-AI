import { describe, expect, it } from "vitest";

import { readSse, type SseMessage } from "./sse";

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function collect(chunks: string[]): Promise<SseMessage[]> {
  const out: SseMessage[] = [];
  for await (const message of readSse(streamOf(chunks))) out.push(message);
  return out;
}

describe("readSse", () => {
  it("parses events, ignores heartbeats and joins multi-line data", async () => {
    const messages = await collect([
      ": heartbeat\n\n",
      'event: status\ndata: {"stage":"retrieving"}\n\n',
      "event: delta\ndata: a\ndata: b\n\n",
    ]);
    expect(messages).toEqual([
      { event: "status", data: '{"stage":"retrieving"}' },
      { event: "delta", data: "a\nb" },
    ]);
  });

  it("handles frames split across chunks, CRLF and multi-byte characters", async () => {
    const messages = await collect([
      "event: delta\r\nda",
      "ta: h\u00e9llo\r",
      "\n\r\n",
      "data: x\n\n",
    ]);
    expect(messages).toEqual([
      { event: "delta", data: "h\u00e9llo" },
      { event: "message", data: "x" },
    ]);
  });

  it("drops an unterminated final event", async () => {
    expect(await collect(["event: done\ndata: {}"])).toEqual([]);
  });
});
