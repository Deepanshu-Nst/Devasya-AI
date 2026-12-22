import pg from "pg";
import { z } from "zod";
import type { Logger } from "../logger.js";
import { errorClass } from "../observability.js";
import type { AccessEvent, ListenerState, ListenerStatus } from "./types.js";

export const ACCESS_CHANNEL = "devasya_access";

/** The slice of a dedicated Postgres connection the listener needs. Replaceable in tests. */
export interface ListenerClient {
  connect(): Promise<void>;
  listen(channel: string): Promise<void>;
  onNotification(callback: (channel: string, payload: string | undefined) => void): void;
  onError(callback: (error: unknown) => void): void;
  onEnd(callback: () => void): void;
  end(): Promise<void>;
  /** Backend process id once connected (tests only; never logged). */
  backendPid(): Promise<number>;
}

export type ListenerClientFactory = () => ListenerClient;

/** A dedicated `pg.Client` (never a pool client) for LISTEN. */
export function createPgListenerClientFactory(connectionString: string): ListenerClientFactory {
  return () => {
    const client = new pg.Client({
      connectionString,
      keepAlive: true,
      connectionTimeoutMillis: 5000,
      application_name: "devasya-collab-listener",
    });
    return {
      connect: async () => {
        await client.connect();
      },
      listen: async (channel) => {
        // The channel is a constant identifier, never user input.
        await client.query(`LISTEN ${pg.escapeIdentifier(channel)}`);
      },
      onNotification: (cb) => {
        client.on("notification", (m) => {
          cb(m.channel, m.payload);
        });
      },
      onError: (cb) => {
        client.on("error", cb);
      },
      onEnd: (cb) => {
        client.on("end", cb);
      },
      end: () => client.end(),
      backendPid: async () => {
        const r = await client.query<{ pid: number }>("SELECT pg_backend_pid() AS pid");
        return r.rows[0]?.pid ?? 0;
      },
    };
  };
}

const uuid = z.uuid();
const eventSchema = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("membership"),
    op: z.enum(["update", "delete"]),
    workspace_id: uuid,
    user_id: uuid,
  }),
  z.object({
    type: z.literal("page"),
    op: z.literal("archived"),
    workspace_id: uuid,
    page_id: uuid,
  }),
]);

/** Returns null for anything that is not a valid access event. */
export function parseAccessEvent(payload: string | undefined): AccessEvent | null {
  if (payload === undefined) return null;
  let json: unknown;
  try {
    json = JSON.parse(payload);
  } catch {
    return null;
  }
  const parsed = eventSchema.safeParse(json);
  if (!parsed.success) return null;
  const e = parsed.data;
  return e.type === "membership"
    ? { type: "membership", op: e.op, workspaceId: e.workspace_id, userId: e.user_id }
    : { type: "page", op: "archived", workspaceId: e.workspace_id, pageId: e.page_id };
}

export interface ListenerOptions {
  factory: ListenerClientFactory;
  logger: Logger;
  /** A valid event, or null for an unparseable notification (caller re-checks everything). */
  onEvent: (event: AccessEvent | null) => void;
  /** Called every time LISTEN is (re)established. Notifications sent before were lost. */
  onListening: () => void;
  baseDelayMs?: number;
  maxDelayMs?: number;
  random?: () => number;
}

/** LISTEN devasya_access with exponential backoff + jitter reconnects. */
export class AccessListener {
  private state: ListenerState = "stopped";
  private client: ListenerClient | null = null;
  private timer: NodeJS.Timeout | null = null;
  private generation = 0;
  private attempts = 0;
  private connects = 0;
  private failures = 0;
  private readonly base: number;
  private readonly max: number;
  private readonly random: () => number;

  constructor(private readonly options: ListenerOptions) {
    this.base = options.baseDelayMs ?? 500;
    this.max = options.maxDelayMs ?? 30_000;
    this.random = options.random ?? Math.random;
  }

  status(): ListenerStatus {
    return { state: this.state, connects: this.connects, failures: this.failures };
  }

  /** Test helper: backend pid of the live listener connection. */
  async backendPid(): Promise<number | null> {
    return this.state === "listening" && this.client !== null ? this.client.backendPid() : null;
  }

  start(): void {
    if (this.state !== "stopped") return;
    this.attempt();
  }

  async stop(): Promise<void> {
    this.generation += 1;
    this.state = "stopped";
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    const client = this.client;
    this.client = null;
    if (client !== null) await end(client);
  }

  private attempt(): void {
    this.state = "connecting";
    this.timer = null;
    const generation = this.generation;
    const client = this.options.factory();
    this.client = client;
    const fail = (error: unknown): void => {
      if (generation !== this.generation) return;
      this.fail(client, error);
    };
    client.onNotification((channel, payload) => {
      if (generation !== this.generation || channel !== ACCESS_CHANNEL) return;
      this.options.onEvent(parseAccessEvent(payload));
    });
    client.onError(fail);
    client.onEnd(() => {
      fail(new Error("listener connection ended"));
    });
    void (async () => {
      try {
        await client.connect();
        await client.listen(ACCESS_CHANNEL);
      } catch (error) {
        fail(error);
        return;
      }
      if (generation !== this.generation) {
        await end(client);
        return;
      }
      this.state = "listening";
      this.attempts = 0;
      this.connects += 1;
      this.options.logger.info("access listener listening", { channel: ACCESS_CHANNEL });
      this.options.onListening();
    })();
  }

  private fail(client: ListenerClient, error: unknown): void {
    if (this.client !== client) return;
    this.client = null;
    this.generation += 1;
    this.failures += 1;
    this.state = "backoff";
    const ceiling = Math.min(this.max, this.base * 2 ** this.attempts);
    this.attempts += 1;
    // Equal jitter: half fixed, half random, so retries spread out but never spin.
    const delay = Math.round(ceiling / 2 + (this.random() * ceiling) / 2);
    this.options.logger.warn("access listener lost, retrying", {
      errorClass: errorClass(error),
      retryInMs: delay,
    });
    void end(client);
    this.timer = setTimeout(() => {
      this.attempt();
    }, delay);
    this.timer.unref();
  }
}

async function end(client: ListenerClient): Promise<void> {
  try {
    await client.end();
  } catch {
    // Already closed.
  }
}
