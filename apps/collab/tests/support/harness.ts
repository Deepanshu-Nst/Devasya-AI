import { HocuspocusProvider } from "@hocuspocus/provider";
import type { Server } from "@hocuspocus/server";
import * as Y from "yjs";
import { PostgresDocumentAuthorizer } from "../../src/authorization.js";
import { loadConfig, type CollabConfig } from "../../src/config.js";
import { createJwtVerifier } from "../../src/jwt.js";
import { createLogger, type Logger } from "../../src/logger.js";
import type { ErrorContext, ErrorReporter } from "../../src/observability.js";
import { PostgresDocumentStore, type DocumentStore } from "../../src/persistence.js";
import { AccessControl, type ListenerClientFactory } from "../../src/access/index.js";
import { createCollabServer } from "../../src/server.js";
import { ISSUER, type TestKeys } from "./jwt.js";
import { COLLAB_URL } from "./db.js";
import type { Queryable } from "../../src/db.js";
import pg from "pg";

export const ORIGIN = "http://localhost:3000";

export function testConfig(overrides: Record<string, string> = {}): CollabConfig {
  return loadConfig({
    COLLAB_PORT: "0",
    COLLAB_ENV: "test",
    SUPABASE_URL: "http://127.0.0.1:54329",
    COLLAB_DATABASE_URL: COLLAB_URL,
    COLLAB_STORE_DEBOUNCE_MS: "50",
    COLLAB_STORE_MAX_DEBOUNCE_MS: "200",
    ...overrides,
  });
}

export interface CapturedError {
  error: unknown;
  context: ErrorContext;
}

export interface Harness {
  server: Server;
  access: AccessControl;
  url: string;
  logs: string[];
  errors: CapturedError[];
  pool: pg.Pool;
  stop(): Promise<void>;
}

export interface HarnessOptions {
  keys: TestKeys;
  config?: CollabConfig;
  wrapStore?: (inner: DocumentStore) => DocumentStore;
  /** Replaces the Postgres LISTEN client (unit tests of listener recovery). */
  listenerFactory?: ListenerClientFactory | null;
  /** Skips the listener entirely (lease / sweep-only tests). */
  noListener?: boolean;
  listenerBaseDelayMs?: number;
  /** Replaces the database used for re-checks (failure injection). */
  accessDb?: (pool: pg.Pool) => Queryable;
}

export async function startHarness(options: HarnessOptions): Promise<Harness> {
  const config = options.config ?? testConfig();
  if (config.supabase === null) throw new Error("supabase config required");
  const pool = new pg.Pool({ connectionString: COLLAB_URL, max: 4 });
  const logs: string[] = [];
  const errors: CapturedError[] = [];
  const logger: Logger = createLogger("debug", (line) => logs.push(line));
  const reporter: ErrorReporter = {
    capture: (error, context) => errors.push({ error, context }),
    close: () => Promise.resolve(),
  };
  const store = new PostgresDocumentStore(pool);
  const access = new AccessControl({
    logger,
    db: options.accessDb ? options.accessDb(pool) : pool,
    recheckMs: config.authzRecheckMs,
    maxStalenessMs: config.authzMaxStalenessMs,
    ...(options.noListener === true
      ? {}
      : options.listenerFactory === undefined
        ? { listenerUrl: COLLAB_URL }
        : { listenerFactory: options.listenerFactory }),
    listenerBaseDelayMs: options.listenerBaseDelayMs ?? 100,
    listenerMaxDelayMs: 500,
  });
  const server = createCollabServer(config, {
    access,
    logger,
    reporter,
    verifier: createJwtVerifier(config.supabase, { keyResolver: options.keys.resolver }),
    authorizer: new PostgresDocumentAuthorizer(pool),
    // Internal document service (active only when config.internalSecret is set).
    internalDb: pool,
    store: options.wrapStore ? options.wrapStore(store) : store,
    readiness: async () => {
      await pool.query("SELECT 1");
      return true;
    },
  });
  await server.listen();
  return {
    server,
    access,
    url: `ws://127.0.0.1:${String(server.address.port)}`,
    logs,
    errors,
    pool,
    stop: async () => {
      await server.destroy();
      await pool.end();
    },
  };
}

/** Node's global WebSocket with an Origin header (browsers send it automatically). */
export function originWebSocket(origin: string = ORIGIN): typeof WebSocket {
  return class extends WebSocket {
    constructor(url: string | URL) {
      super(url, { headers: { Origin: origin } });
    }
  };
}

export const DEFAULT_ISSUER = ISSUER;

export interface ConnectResult {
  provider: HocuspocusProvider;
  doc: Y.Doc;
  outcome: "synced" | "denied";
  readOnly: boolean;
}

export async function connect(
  url: string,
  name: string,
  token: string,
  options: { origin?: string; doc?: Y.Doc } = {},
): Promise<ConnectResult> {
  const doc = options.doc ?? new Y.Doc();
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      provider.destroy();
      reject(new Error("connect timeout"));
    }, 8000);
    const finish = (outcome: "synced" | "denied"): void => {
      clearTimeout(timer);
      resolve({
        provider,
        doc,
        outcome,
        readOnly: provider.authorizedScope === "readonly",
      });
    };
    const provider = new HocuspocusProvider({
      url,
      name,
      token,
      document: doc,
      WebSocketPolyfill: originWebSocket(options.origin),
      onSynced: () => {
        finish("synced");
      },
      onAuthenticationFailed: () => {
        finish("denied");
      },
    });
  });
}

export async function waitFor(
  predicate: () => boolean | Promise<boolean>,
  timeoutMs = 8000,
): Promise<void> {
  const start = Date.now();
  while (!(await predicate())) {
    if (Date.now() - start > timeoutMs) throw new Error("waitFor timeout");
    await new Promise((r) => setTimeout(r, 25));
  }
}

export function docName(workspaceId: string, pageId: string): string {
  return `workspace/${workspaceId}/page/${pageId}`;
}

export const FRAGMENT = "document-store";
