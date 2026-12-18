import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { Server } from "@hocuspocus/server";
import { loadConfig } from "../src/config.js";
import { createLogger } from "../src/logger.js";
import { createCollabServer } from "../src/server.js";

const DOC = "workspace:ws1:page:pg1";

// Hocuspocus wire format: varString documentName, varUint messageType (2 = Auth),
// then for Auth: varUint authType (0 = token, 1 = permission denied, 2 = authenticated), varString.
function varUint(n: number): number[] {
  const out: number[] = [];
  let v = n;
  while (v > 0x7f) {
    out.push(0x80 | (v & 0x7f));
    v >>>= 7;
  }
  out.push(v);
  return out;
}

function varString(s: string): number[] {
  const bytes = new TextEncoder().encode(s);
  return [...varUint(bytes.length), ...bytes];
}

function authMessage(documentName: string, token: string): Uint8Array {
  return Uint8Array.from([
    ...varString(documentName),
    ...varUint(2),
    ...varUint(0),
    ...varString(token),
  ]);
}

interface Reply {
  documentName: string;
  messageType: number;
  authType: number;
  reason: string;
}

function readVarUint(b: Uint8Array, pos: { i: number }): number {
  let result = 0;
  let shift = 0;
  for (;;) {
    const byte = b[pos.i++] ?? 0;
    result |= (byte & 0x7f) << shift;
    if ((byte & 0x80) === 0) return result;
    shift += 7;
  }
}

function readVarString(b: Uint8Array, pos: { i: number }): string {
  const len = readVarUint(b, pos);
  const s = new TextDecoder().decode(b.subarray(pos.i, pos.i + len));
  pos.i += len;
  return s;
}

function decodeReply(b: Uint8Array): Reply {
  const pos = { i: 0 };
  return {
    documentName: readVarString(b, pos),
    messageType: readVarUint(b, pos),
    authType: readVarUint(b, pos),
    reason: readVarString(b, pos),
  };
}

function firstReply(url: string, token: string): Promise<Reply> {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url);
    ws.binaryType = "arraybuffer";
    const timer = setTimeout(() => {
      ws.close();
      reject(new Error("timeout waiting for server reply"));
    }, 5000);
    ws.addEventListener("open", () => {
      ws.send(authMessage(DOC, token));
    });
    ws.addEventListener("message", (event) => {
      clearTimeout(timer);
      ws.close();
      resolve(decodeReply(new Uint8Array(event.data as ArrayBuffer)));
    });
    ws.addEventListener("error", () => {
      clearTimeout(timer);
      reject(new Error("websocket error"));
    });
  });
}

describe("collab server", () => {
  let server: Server;
  let base: string;

  beforeEach(async () => {
    const config = loadConfig({ COLLAB_PORT: "0", COLLAB_ENV: "test" });
    server = createCollabServer(config, { logger: createLogger("error", () => undefined) });
    await server.listen();
    base = `127.0.0.1:${String(server.address.port)}`;
  });

  afterEach(async () => {
    await server.destroy();
  });

  it("GET /health returns 200 JSON", async () => {
    const res = await fetch(`http://${base}/health`);
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toContain("application/json");
    expect(await res.json()).toEqual({ status: "ok", service: "devasya-collab", version: "0.1.0" });
  });

  it("returns 404 for other paths", async () => {
    const res = await fetch(`http://${base}/`);
    expect(res.status).toBe(404);
    expect(await res.json()).toEqual({ error: "not_found" });
  });

  it.each([["valid-looking-token"], [""]])("denies the connection (token %j)", async (token) => {
    const reply = await firstReply(`ws://${base}`, token);
    expect(reply.documentName).toBe(DOC);
    expect(reply.messageType).toBe(2); // Auth
    expect(reply.authType).toBe(1); // PermissionDenied
    expect(reply.reason).toBe("permission-denied");
  });
});
