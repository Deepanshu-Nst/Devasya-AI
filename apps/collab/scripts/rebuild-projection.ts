/**
 * Rebuilds the `blocks` projection from the stored Yjs state, as the devasya_collab role.
 *
 *   pnpm --filter @devasya/collab projection:rebuild -- --workspace <uuid> [--page <uuid>]
 *
 * The scope is mandatory: a workspace, or one page of it. The page version is not bumped.
 * Reads COLLAB_DATABASE_URL (never printed). Prints counts only, never document text.
 */
import { parseArgs } from "node:util";
import pg from "pg";
import { createLogger } from "../src/logger.js";
import { createLogOnlyReporter } from "../src/observability.js";
import { rebuildProjection } from "../src/projection/rebuild.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const USAGE =
  "usage: projection:rebuild -- --workspace <uuid> [--page <uuid>]  (COLLAB_DATABASE_URL required)";

function fail(message: string): never {
  process.stderr.write(`${message}\n${USAGE}\n`);
  process.exit(2);
}

async function main(): Promise<void> {
  // `pnpm run script -- args` may forward the separator itself.
  const argv = process.argv
    .slice(2)
    .filter((a, i, all) => !(a === "--" && all.indexOf("--") === i));
  const { values } = parseArgs({
    args: argv,
    options: { workspace: { type: "string" }, page: { type: "string" } },
    strict: true,
  });
  const workspaceId = values.workspace;
  const pageId = values.page;
  if (workspaceId === undefined || !UUID.test(workspaceId)) fail("--workspace <uuid> is required");
  if (pageId !== undefined && !UUID.test(pageId)) fail("--page must be a uuid");
  const url = process.env["COLLAB_DATABASE_URL"];
  if (url === undefined || url === "") fail("COLLAB_DATABASE_URL is not set");

  const pool = new pg.Pool({
    connectionString: url,
    max: 2,
    application_name: "devasya-collab-rebuild",
  });
  pool.on("error", () => undefined);
  const logger = createLogger("info");
  try {
    const summary = await rebuildProjection(
      pool,
      { workspaceId, ...(pageId === undefined ? {} : { pageId }) },
      { logger, reporter: createLogOnlyReporter(logger) },
    );
    process.stdout.write(
      `${JSON.stringify({ workspaceId, pageId: pageId ?? null, ...summary })}\n`,
    );
    if (summary.failed > 0) process.exitCode = 1;
  } finally {
    await pool.end();
  }
}

main().catch((error: unknown) => {
  process.stderr.write(
    `projection rebuild failed: ${error instanceof Error ? error.constructor.name : "error"}\n`,
  );
  process.exit(1);
});
