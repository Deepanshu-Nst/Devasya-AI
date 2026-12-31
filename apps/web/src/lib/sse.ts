/**
 * Minimal Server-Sent Events reader over a fetch body (never EventSource: it cannot send an
 * Authorization header). Implements the parts of the SSE format the API uses: `event:` and
 * `data:` fields, comment lines (heartbeats), CRLF/LF/CR line endings, multi-line data.
 */
export interface SseMessage {
  event: string;
  data: string;
}

export async function* readSse(
  body: ReadableStream<Uint8Array>,
  signal?: AbortSignal,
): AsyncGenerator<SseMessage, void, void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const onAbort = () => void reader.cancel().catch(() => undefined);
  signal?.addEventListener("abort", onAbort, { once: true });

  let buffer = "";
  let event = "";
  let data: string[] = [];

  function* processLine(line: string): Generator<SseMessage> {
    if (line === "") {
      if (data.length > 0) yield { event: event || "message", data: data.join("\n") };
      event = "";
      data = [];
      return;
    }
    if (line.startsWith(":")) return; // comment / heartbeat
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
    // `id` and `retry` are not used.
  }

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      // A lone trailing CR may be the first half of CRLF: keep it for the next chunk.
      const hold = buffer.endsWith("\r") ? 1 : 0;
      const ready = buffer.slice(0, buffer.length - hold);
      const lines = ready.split(/\r\n|\n|\r/);
      buffer = lines.pop()! + buffer.slice(buffer.length - hold);
      for (const line of lines) yield* processLine(line);
    }
    buffer += decoder.decode();
    if (buffer) for (const line of buffer.split(/\r\n|\n|\r/)) yield* processLine(line);
    // An unterminated final event is dropped on purpose: it was not completed by the server.
  } finally {
    signal?.removeEventListener("abort", onAbort);
    reader.releaseLock();
  }
}
