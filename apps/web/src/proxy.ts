import { NextResponse, type NextRequest } from "next/server";

import { isPublicPath, signInUrlPath } from "@/lib/auth/route-access";
import { DEFAULT_NEXT_PATH } from "@/lib/auth/safe-redirect";
import { buildCsp, generateNonce } from "@/lib/csp";
import { env } from "@/lib/env";
import { isSupabaseConfigured } from "@/lib/supabase/config";
import { refreshSession } from "@/lib/supabase/proxy";

function withCsp(response: NextResponse, csp: string): NextResponse {
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

function redirectKeepingCookies(
  request: NextRequest,
  path: string,
  from: NextResponse,
  csp: string,
): NextResponse {
  const redirect = NextResponse.redirect(new URL(path, request.url));
  for (const cookie of from.cookies.getAll()) redirect.cookies.set(cookie);
  for (const name of ["cache-control", "expires", "pragma"]) {
    const value = from.headers.get(name);
    if (value) redirect.headers.set(name, value);
  }
  return withCsp(redirect, csp);
}

/**
 * Per-request CSP nonce, Supabase session refresh and route protection.
 * Authorisation is re-checked server-side in the (app) layout with getClaims().
 */
export async function proxy(request: NextRequest): Promise<NextResponse> {
  const nonce = generateNonce();
  const csp = buildCsp({
    nonce,
    isDev: process.env.NODE_ENV === "development",
    apiUrl: env.NEXT_PUBLIC_API_BASE_URL,
    collabUrl: env.NEXT_PUBLIC_COLLAB_URL,
    supabaseUrl: env.NEXT_PUBLIC_SUPABASE_URL,
    sentryDsn: env.NEXT_PUBLIC_SENTRY_DSN,
    siteUrl: env.NEXT_PUBLIC_SITE_URL,
  });

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);

  const { pathname, search } = request.nextUrl;
  const session = isSupabaseConfigured()
    ? await refreshSession(request, requestHeaders)
    : {
        userId: null,
        expired: false,
        response: NextResponse.next({ request: { headers: requestHeaders } }),
      };

  if (!isPublicPath(pathname) && session.userId === null) {
    return redirectKeepingCookies(
      request,
      signInUrlPath(`${pathname}${search}`, session.expired ? "session-expired" : undefined),
      session.response,
      csp,
    );
  }
  if (pathname === "/sign-in" && session.userId !== null) {
    return redirectKeepingCookies(request, DEFAULT_NEXT_PATH, session.response, csp);
  }
  return withCsp(session.response, csp);
}

export const config = {
  matcher: [
    // Skip static assets and the auth route handlers (they manage cookies themselves).
    "/((?!_next/static|_next/image|favicon\\.ico|manifest\\.webmanifest|auth/|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)",
  ],
};
