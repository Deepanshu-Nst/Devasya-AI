import type { ErrorEvent, Breadcrumb } from "@sentry/nextjs";

import { scrubBreadcrumb, scrubEvent } from "./scrub";

export interface SentryEnv {
  dsn: string | undefined;
  environment: string | undefined;
  release: string | undefined;
  tracesSampleRate: number | undefined;
  nodeEnv: string | undefined;
}

/** 0.1 in production, 0 elsewhere, unless NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE is set. */
export function resolveTracesSampleRate(env: SentryEnv): number {
  if (env.tracesSampleRate !== undefined) return env.tracesSampleRate;
  return env.nodeEnv === "production" ? 0.1 : 0;
}

export interface SentryRuntimeOptions {
  dsn: string | undefined;
  enabled: boolean;
  environment: string;
  release: string | undefined;
  tracesSampleRate: number;
  sendDefaultPii: false;
  beforeSend: (event: ErrorEvent) => ErrorEvent | null;
  beforeBreadcrumb: (crumb: Breadcrumb) => Breadcrumb | null;
}

/** Shared by the browser, Node and edge Sentry configs. Disabled without a DSN. */
export function buildSentryOptions(env: SentryEnv): SentryRuntimeOptions {
  return {
    dsn: env.dsn,
    enabled: Boolean(env.dsn),
    environment: env.environment ?? env.nodeEnv ?? "development",
    release: env.release,
    tracesSampleRate: resolveTracesSampleRate(env),
    sendDefaultPii: false,
    beforeSend: (event) => scrubEvent(event),
    beforeBreadcrumb: (crumb) => scrubBreadcrumb(crumb),
  };
}
