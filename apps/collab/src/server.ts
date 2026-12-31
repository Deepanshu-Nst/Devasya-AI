import { Server } from "@hocuspocus/server";
import {
  authenticateConnection,
  AuthenticationError,
  type AuthenticatedGrant,
  type TokenVerifier,
} from "./auth.js";
import { AccessControl } from "./access/index.js";
import type { DocumentAuthorizer } from "./authorization.js";
import type { CollabConfig } from "./config.js";
import type { Queryable } from "./db.js";
import { handleHttpRequest, type ReadinessCheck } from "./health.js";
import { DocumentService, createInternalApi } from "./internal/index.js";
import type { Logger } from "./logger.js";
import { createLogOnlyReporter, errorClass, type ErrorReporter } from "./observability.js";
import { isOriginAllowed } from "./origin.js";
import { NotConfiguredDocumentStore, encodeDocument, type DocumentStore } from "./persistence.js";
import { VERSION } from "./version.js";

const RETRY_INTERVAL_MS = 15_000;

export class PersistenceFailedError extends Error {
  constructor(operation: string, cause: string) {
    super(`Document ${operation} failed (${cause})`);
    this.name = "PersistenceFailedError";
  }
}

export interface CollabDeps {
  logger: Logger;
  /** null/absent: every connection is rejected (authMode=disabled). */
  verifier?: TokenVerifier | null;
  authorizer?: DocumentAuthorizer | null;
  store?: DocumentStore;
  reporter?: ErrorReporter;
  readiness?: ReadinessCheck | null;
  /** Live authorisation (leases, listener, sweep). Default: leases only, no database. */
  access?: AccessControl;
  /**
   * Database (devasya_collab) for the internal document service. The service is active only
   * when this and `config.internalSecret` are both set; otherwise `/internal/v1/*` answers 404.
   */
  internalDb?: Queryable;
}

/** Context returned by onAuthenticate. Never contains the token. */
export type ConnectionContext = AuthenticatedGrant;

/** Builds (does not start) the Hocuspocus server. */
export function createCollabServer(config: CollabConfig, deps: CollabDeps): Server {
  const { logger } = deps;
  const verifier = deps.verifier ?? null;
  const authorizer = deps.authorizer ?? null;
  const store = deps.store ?? new NotConfiguredDocumentStore();
  const reporter = deps.reporter ?? createLogOnlyReporter(logger);
  const readiness = deps.readiness ?? null;
  const access =
    deps.access ??
    new AccessControl({
      logger,
      db: null,
      recheckMs: config.authzRecheckMs,
      maxStalenessMs: config.authzMaxStalenessMs,
    });
  let retryTimer: NodeJS.Timeout | undefined;

  /**
   * Logs (document name and error class only), reports to Sentry, and returns a sanitized
   * error to throw. Hocuspocus prints thrown errors with console.error, so the original
   * message (which may embed SQL details) is not propagated.
   */
  const failure = (operation: "load" | "store", documentName: string, error: unknown): Error => {
    logger.error(`document ${operation} failed`, { documentName, errorClass: errorClass(error) });
    reporter.capture(error, { operation, documentName });
    return new PersistenceFailedError(operation, errorClass(error));
  };

  const internal =
    config.internalSecret !== undefined && deps.internalDb !== undefined
      ? createInternalApi({
          secret: config.internalSecret,
          db: deps.internalDb,
          logger,
          reporter,
          service: new DocumentService({
            hocuspocus: () => server.hocuspocus,
            db: deps.internalDb,
            logger,
            reporter,
          }),
        })
      : null;

  const server: Server = new Server({
    address: config.host,
    port: config.port,
    name: "devasya-collab",
    quiet: true,
    stopOnSignals: false,
    debounce: config.storeDebounceMs,
    maxDebounce: config.storeMaxDebounceMs,
    // Store immediately when the last client leaves instead of waiting for the debounce.
    unloadImmediately: true,

    onRequest: async ({ request, response }) => {
      // Internal document service (API only, signed requests). Disabled: falls through to 404.
      if (internal !== null && (await internal.handle(request, response))) {
        // eslint-disable-next-line @typescript-eslint/prefer-promise-reject-errors -- see below.
        return Promise.reject(undefined);
      }
      await handleHttpRequest(request, response, VERSION, readiness, () => ({
        access: access.status(),
      }));
      // Hocuspocus v4 writes its own "Welcome" 200 response after this hook
      // resolves. Rejecting without an error stops that and is not rethrown.
      // eslint-disable-next-line @typescript-eslint/prefer-promise-reject-errors -- Hocuspocus v4 only skips its default response on a falsy rejection; an Error would be rethrown.
      return Promise.reject(undefined);
    },

    onUpgrade: ({ request, socket }) => {
      const header = request.headers.origin;
      const origin = typeof header === "string" ? header : undefined;
      if (isOriginAllowed(origin, config.allowedOrigins)) return Promise.resolve();
      logger.warn("connection rejected", { reason: "origin_not_allowed" });
      const raw = socket as { write(data: string): unknown; destroy(): unknown };
      raw.write("HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
      raw.destroy();
      // A falsy rejection stops the upgrade without Hocuspocus rethrowing.
      // eslint-disable-next-line @typescript-eslint/prefer-promise-reject-errors -- see onRequest.
      return Promise.reject(undefined);
    },

    onConnect: ({ documentName, socketId }) => {
      logger.info("connection opened", { socketId, documentName: safeName(documentName) });
      return Promise.resolve();
    },

    onAuthenticate: async ({ token, documentName, socketId, connectionConfig }) => {
      try {
        const grant = await authenticateConnection(
          { token, documentName },
          {
            verifier,
            authorizer,
            onInternalError: (error) => {
              reporter.capture(error, { operation: "authenticate" });
            },
          },
        );
        // Server-enforced: Hocuspocus drops document updates from a readOnly connection.
        connectionConfig.readOnly = grant.role === "viewer";
        logger.info("connection authenticated", {
          socketId,
          documentName,
          userId: grant.userId,
          role: grant.role,
        });
        const context: ConnectionContext = grant;
        return context;
      } catch (error) {
        logger.warn("connection rejected", {
          socketId,
          reason: error instanceof AuthenticationError ? error.category : "internal_error",
        });
        throw error instanceof AuthenticationError
          ? error
          : new AuthenticationError("internal_error");
      }
    },

    onLoadDocument: async ({ documentName }) => {
      try {
        // Returning bytes makes Hocuspocus apply them with Y.applyUpdate.
        const state = await store.load(documentName);
        return state ?? undefined;
      } catch (error) {
        throw failure("load", documentName, error);
      }
    },

    onStoreDocument: async ({ documentName, document }) => {
      // Depends only on the verified document name: store hooks also run after the last
      // client left and for server-side changes, when no connection context exists.
      try {
        await store.store(documentName, encodeDocument(document));
      } catch (error) {
        throw failure("store", documentName, error);
      }
    },

    // Hocuspocus unloads a document as soon as the last client leaves, even when its
    // last store failed. Retry once more here and veto the unload if that fails, so
    // unsaved state stays in memory (and is retried by the timer and on shutdown).
    beforeUnloadDocument: async ({ instance, documentName, document }) => {
      if (!instance.failedStores.has(documentName)) return;
      try {
        await store.store(documentName, encodeDocument(document));
        instance.failedStores.delete(documentName);
      } catch (error) {
        throw failure("store", documentName, error);
      }
    },

    onListen: ({ instance }) => {
      access.start();
      retryTimer = setInterval(() => {
        instance.retryFailedStores();
      }, RETRY_INTERVAL_MS);
      retryTimer.unref();
      return Promise.resolve();
    },

    onDestroy: async () => {
      if (retryTimer !== undefined) clearInterval(retryTimer);
      await access.stop();
    },

    // Registers the live connection so a lease, a notification or a sweep can close it.
    connected: async ({ connection, socketId, documentName, context }) => {
      await access.register(connection, socketId, documentName, context as ConnectionContext);
    },

    // Second guard: nothing is applied after the lease ended or the connection was revoked.
    beforeHandleMessage: ({ connection, context }) => {
      access.guardMessage(connection, context);
      return Promise.resolve();
    },

    onDisconnect: ({ socketId, documentName, context }) => {
      const ctx = context as Partial<ConnectionContext> | undefined;
      access.disconnected(socketId, documentName);
      logger.info("connection closed", {
        socketId,
        documentName,
        ...(ctx?.userId === undefined ? {} : { userId: ctx.userId }),
      });
      return Promise.resolve();
    },
  });
  return server;
}

function safeName(name: unknown): string {
  return typeof name === "string" ? name.slice(0, 120) : "";
}
