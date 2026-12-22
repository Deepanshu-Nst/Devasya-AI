import type { Server } from "@hocuspocus/server";
import { AccessControl } from "./access/index.js";
import { PostgresDocumentAuthorizer } from "./authorization.js";
import type { CollabConfig } from "./config.js";
import { createDatabase, type Database } from "./db.js";
import { createJwtVerifier } from "./jwt.js";
import type { Logger } from "./logger.js";
import { createLogOnlyReporter, createSentryReporter } from "./observability.js";
import { PostgresDocumentStore } from "./persistence.js";
import { createCollabServer } from "./server.js";
import { VERSION } from "./version.js";

export interface Runtime {
  server: Server;
  /** Flushes pending stores, then closes the database pool and the error reporter. */
  shutdown(): Promise<void>;
}

/** Wires production dependencies from configuration. */
export function createRuntime(config: CollabConfig, logger: Logger): Runtime {
  const reporter =
    config.sentryDsn === undefined
      ? createLogOnlyReporter(logger)
      : createSentryReporter(config.sentryDsn, config.env, logger, VERSION);

  let db: Database | null = null;
  if (config.databaseUrl !== undefined) {
    db = createDatabase(config.databaseUrl, config.dbPoolMax);
  }
  const pool = db;
  if (config.internalSecret !== undefined && config.authMode !== "supabase") {
    logger.warn("internal document service disabled", {
      reason: "requires COLLAB_AUTH_MODE=supabase",
    });
  }

  const server =
    config.authMode === "supabase" && config.supabase !== null && pool !== null
      ? createCollabServer(config, {
          logger,
          reporter,
          verifier: createJwtVerifier(config.supabase),
          authorizer: new PostgresDocumentAuthorizer(pool),
          store: new PostgresDocumentStore(pool, { logger, reporter }),
          // Active only when COLLAB_INTERNAL_SECRET is set (config.internalSecret).
          internalDb: pool,
          access: new AccessControl({
            logger,
            db: pool,
            recheckMs: config.authzRecheckMs,
            maxStalenessMs: config.authzMaxStalenessMs,
            ...(config.listenerEnabled && config.databaseUrl !== undefined
              ? { listenerUrl: config.databaseUrl }
              : {}),
          }),
          readiness: async () => {
            await pool.query("SELECT 1");
            return true;
          },
        })
      : createCollabServer(config, { logger, reporter });

  return {
    server,
    shutdown: async () => {
      try {
        await server.destroy();
      } finally {
        await pool?.end();
        await reporter.close();
      }
    },
  };
}
