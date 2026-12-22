import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { createCollabServer } from "../src/server.js";
import { createLogger } from "../src/logger.js";
import { loadConfig } from "../src/config.js";
import type { Server } from "@hocuspocus/server";

// authMode=disabled: the M1 fail-closed behaviour still holds.
describe("collab server (auth disabled)", () => {
  let server: Server;
  let base: string;

  beforeAll(async () => {
    server = createCollabServer(loadConfig({ COLLAB_PORT: "0", COLLAB_ENV: "test" }), {
      logger: createLogger("error", () => undefined),
    });
    await server.listen();
    base = `127.0.0.1:${String(server.address.port)}`;
  });
  afterAll(async () => {
    await server.destroy();
  });
  afterEach(() => undefined);

  it("GET /health returns 200 JSON", async () => {
    const res = await fetch(`http://${base}/health`);
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toContain("application/json");
    expect(await res.json()).toEqual({ status: "ok", service: "devasya-collab", version: "0.1.0" });
  });

  it("returns 404 for other paths and for /ready without a database", async () => {
    expect((await fetch(`http://${base}/`)).status).toBe(404);
    expect((await fetch(`http://${base}/ready`)).status).toBe(404);
  });

  it("rejects a WebSocket upgrade without an allowed Origin", async () => {
    const result = await new Promise<string>((resolve) => {
      const ws = new WebSocket(`ws://${base}`);
      ws.addEventListener("open", () => {
        resolve("open");
      });
      ws.addEventListener("error", () => {
        resolve("rejected");
      });
    });
    expect(result).toBe("rejected");
  });
});
