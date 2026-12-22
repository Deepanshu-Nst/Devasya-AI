import * as Sentry from "@sentry/nextjs";

import { buildSentryOptions } from "@/lib/observability/sentry-options";
import { readSentryEnv } from "@/lib/observability/sentry-env";

Sentry.init(buildSentryOptions(readSentryEnv()));
