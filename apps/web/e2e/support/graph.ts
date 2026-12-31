import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

import { poll } from "./worker";

/**
 * Read-only check of the knowledge-graph extraction state (M7) for the graph specs. Like
 * support/db.ts, `pg` is resolved from apps/collab and the only statement is a SELECT.
 * `kg_page_state` is written by the indexing worker, so the worker role reads it.
 */
interface PgClient {
  connect(): Promise<void>;
  query<T = Record<string, unknown>>(text: string, values?: unknown[]): Promise<{ rows: T[] }>;
  end(): Promise<void>;
}
type PgModule = { Client: new (config: { connectionString: string }) => PgClient };

const collabRequire = createRequire(
  fileURLToPath(new URL("../../../collab/package.json", import.meta.url)),
);

// Local development placeholder only (see the repository .env.example).
const workerUrl =
  process.env.E2E_WORKER_PG_URL ??
  "postgres://devasya_worker:devasya_worker_dev_password@localhost:5433/devasya_e2e";

export interface GraphPageState {
  status: string;
  entity_count: number;
  edge_count: number;
}

async function readState(pageId: string): Promise<GraphPageState | null> {
  const { Client } = collabRequire("pg") as PgModule;
  const client = new Client({ connectionString: workerUrl });
  await client.connect();
  try {
    const { rows } = await client.query<GraphPageState>(
      "SELECT status, entity_count, edge_count FROM kg_page_state WHERE page_id = $1",
      [pageId],
    );
    return rows[0] ?? null;
  } finally {
    await client.end();
  }
}

/** The indexing worker extracted the page into the graph (entities and edges exist). */
export function waitForGraphExtracted(pageId: string, timeoutMs = 120_000) {
  return poll(
    "the worker to extract the page into the knowledge graph",
    () => readState(pageId),
    (state) => state?.status === "extracted" && state.entity_count > 0,
    timeoutMs,
  );
}
