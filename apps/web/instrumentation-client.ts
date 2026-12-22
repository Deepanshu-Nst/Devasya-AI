import * as Sentry from "@sentry/nextjs";

import { readSentryEnv } from "@/lib/observability/sentry-env";
import { buildSentryOptions } from "@/lib/observability/sentry-options";

Sentry.init(buildSentryOptions(readSentryEnv()));

export const onRouterTransitionStart = Sentry.captureRouterTransitionStart;
