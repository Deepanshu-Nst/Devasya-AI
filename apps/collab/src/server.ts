import { Server } from "@hocuspocus/server";
import { authenticateConnection, type TokenVerifier } from "./auth.js";
import type { CollabConfig } from "./config.js";
import { handleHttpRequest } from "./health.js";
import type { Logger } from "./logger.js";
import { NotConfiguredDocumentStore, encodeDocument, type DocumentStore } from "./persistence.js";
import { VERSION } from "./version.js";

export interface CollabDeps {
  logger: Logger;
  /** M1: always null, so every connection is rejected. */
  verifier?: TokenVerifier | null;
  store?: DocumentStore;
}

/** Builds (does not start) the Hocuspocus server. */
export function createCollabServer(config: CollabConfig, deps: CollabDeps): Server {
  const { logger } = deps;
  const verifier = deps.verifier ?? null;
  const store = deps.store ?? new NotConfiguredDocumentStore();

  return new Server({
    address: config.host,
    port: config.port,
    name: "devasya-collab",
    quiet: true,
    stopOnSignals: false,

    onRequest: ({ request, response }) => {
      handleHttpRequest(request, response, VERSION);
      // Hocuspocus v4 writes its own "Welcome" 200 response after this hook
      // resolves. Rejecting without an error stops that and is not rethrown.
      // eslint-disable-next-line @typescript-eslint/prefer-promise-reject-errors -- Hocuspocus v4 only skips its default response on a falsy rejection; an Error would be rethrown.
      return Promise.reject(undefined);
    },

    onAuthenticate: async ({ token, documentName }) => {
      try {
        const principal = await authenticateConnection({ token, documentName }, verifier);
        return { userId: principal.userId };
      } catch (error) {
        logger.warn("connection rejected", {
          reason: error instanceof Error ? error.message : "unknown",
        });
        throw error;
      }
    },

    onLoadDocument: async ({ documentName }) => {
      // Unreachable in M1: authentication rejects first.
      await store.load(documentName);
    },

    onStoreDocument: async ({ documentName, document }) => {
      // Unreachable in M1: authentication rejects first, so no document is ever loaded.
      await store.store(documentName, encodeDocument(document));
    },
  });
}
