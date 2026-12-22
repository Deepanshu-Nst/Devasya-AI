import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

import { getSupabaseConfig, supabaseCookieOptions } from "./config";

export interface SessionResult {
  /** `sub` of the verified access token, or null when there is no valid session. */
  userId: string | null;
  /** True when auth cookies exist but no valid session could be established. */
  expired: boolean;
  /** Response to continue with (carries refreshed cookies). Copy cookies onto redirects. */
  response: NextResponse;
}

const AUTH_COOKIE_PREFIX = "sb-";

/**
 * Refresh the Supabase session for this request and verify it with getClaims()
 * (JWT signature checked against the project's JWKS). `requestHeaders` are forwarded
 * to the rendering pass (the proxy puts the CSP nonce there).
 */
export async function refreshSession(
  request: NextRequest,
  requestHeaders: Headers,
): Promise<SessionResult> {
  const { url, publishableKey } = getSupabaseConfig();
  let response = NextResponse.next({ request: { headers: requestHeaders } });

  const supabase = createServerClient(url, publishableKey, {
    cookieOptions: supabaseCookieOptions,
    cookies: {
      getAll: () => request.cookies.getAll(),
      setAll: (cookiesToSet, cacheHeaders) => {
        for (const { name, value } of cookiesToSet) request.cookies.set(name, value);
        const forwarded = new Headers(requestHeaders);
        forwarded.set("cookie", request.headers.get("cookie") ?? "");
        response = NextResponse.next({ request: { headers: forwarded } });
        for (const { name, value, options } of cookiesToSet) {
          response.cookies.set(name, value, options);
        }
        for (const [key, value] of Object.entries(cacheHeaders)) response.headers.set(key, value);
      },
    },
  });

  const hadAuthCookies = request.cookies
    .getAll()
    .some((cookie) => cookie.name.startsWith(AUTH_COOKIE_PREFIX));
  const { data, error } = await supabase.auth.getClaims();
  const sub = data?.claims.sub;
  const userId = !error && typeof sub === "string" ? sub : null;
  return { userId, expired: userId === null && hadAuthCookies, response };
}
