// Test helper: stores a BlockNote fixture (with inline formatting) as the Yjs state of a page,
// through collab's own store path (state + version + projection + outbox in one transaction).
// Usage (cwd apps/collab): tsx <this file> <documentName> <fixtureName>
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import pg from "../../../../collab/node_modules/pg/lib/index.js";
import { PostgresDocumentStore } from "../../../../collab/src/persistence.js";

async function main(): Promise<void> {
  const [documentName, fixture] = process.argv.slice(2);
  const url = process.env.COLLAB_DATABASE_URL;
  if (!documentName || !fixture || !url) throw new Error("usage: seed_document <name> <fixture>");
  const bytes = new Uint8Array(
    readFileSync(resolve("tests/fixtures/blocknote", `${fixture}.ydoc.bin`)),
  );
  const pool = new pg.Pool({ connectionString: url, max: 1 });
  try {
    await new PostgresDocumentStore(pool as never).store(documentName, bytes);
  } finally {
    await pool.end();
  }
}

main().catch((error: unknown) => {
  console.error(error instanceof Error ? error.message : "seed failed");
  process.exit(1);
});
