import { withSentryConfig } from "@sentry/nextjs/config";
import type { NextConfig } from "next";

const isHttpsSite = (process.env.NEXT_PUBLIC_SITE_URL ?? "").startsWith("https://");

// The Content-Security-Policy is set per request (with a nonce) in src/proxy.ts.
const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "X-Frame-Options", value: "DENY" },
  // Microphone is allowed for this origin only; voice capture is planned.
  { key: "Permissions-Policy", value: "microphone=(self), camera=(), geolocation=()" },
  ...(isHttpsSite
    ? [{ key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" }]
    : []),
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  typedRoutes: true,
  transpilePackages: ["@devasya/ui"],
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

const hasAuthToken = Boolean(process.env.SENTRY_AUTH_TOKEN);

// With no SENTRY_AUTH_TOKEN nothing is uploaded and the build still succeeds.
export default withSentryConfig(nextConfig, {
  org: process.env.SENTRY_ORG,
  project: process.env.SENTRY_PROJECT,
  authToken: process.env.SENTRY_AUTH_TOKEN,
  silent: !process.env.CI,
  telemetry: false,
  sourcemaps: { disable: !hasAuthToken },
  widenClientFileUpload: hasAuthToken,
});
