import * as Sentry from "@sentry/node";
import type { Logger } from "./logger.js";

export interface ErrorContext {
  /** Short stable label such as "store" or "authorise". */
  operation: string;
  documentName?: string;
}

export interface ErrorReporter {
  capture(error: unknown, context: ErrorContext): void;
  close(): Promise<void>;
}

export function errorClass(error: unknown): string {
  return error instanceof Error ? error.constructor.name : "NonError";
}

/** Reporter that only logs. Used when no Sentry DSN is configured. */
export function createLogOnlyReporter(logger: Logger): ErrorReporter {
  return {
    capture: (error, context) => {
      logger.error("error", {
        operation: context.operation,
        ...(context.documentName === undefined ? {} : { documentName: context.documentName }),
        errorClass: errorClass(error),
      });
    },
    close: () => Promise.resolve(),
  };
}

/** Sentry reporter. Events carry the error class, operation and document name only. */
export function createSentryReporter(
  dsn: string,
  env: string,
  logger: Logger,
  release: string,
): ErrorReporter {
  Sentry.init({
    dsn,
    environment: env,
    release,
    defaultIntegrations: false,
    maxBreadcrumbs: 0,
    beforeSend: (event) => {
      delete event.request;
      delete event.user;
      delete event.extra;
      delete event.contexts;
      delete event.breadcrumbs;
      for (const exception of event.exception?.values ?? []) {
        // Messages can embed SQL parameters or identifiers; keep the class only.
        exception.value = exception.type ?? "Error";
      }
      return event;
    },
  });
  const logOnly = createLogOnlyReporter(logger);
  return {
    capture: (error, context) => {
      logOnly.capture(error, context);
      Sentry.captureException(error, {
        tags: {
          operation: context.operation,
          ...(context.documentName === undefined ? {} : { documentName: context.documentName }),
        },
      });
    },
    close: async () => {
      await Sentry.close(2000);
    },
  };
}
