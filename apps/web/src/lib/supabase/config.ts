import type { CookieOptionsWithName } from "@supabase/ssr";

import { env } from "@/lib/env";

export class SupabaseConfigError extends Error {
  constructor() {
    super(
      "Supabase is not configured. Set NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY.",
    );
    this.name = "SupabaseConfigError";
  }
}

export interface SupabaseConfig {
  url: string;
  publishableKey: string;
}

export function getSupabaseConfig(): SupabaseConfig {
  const url = env.NEXT_PUBLIC_SUPABASE_URL;
  const publishableKey = env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
  if (!url || !publishableKey) throw new SupabaseConfigError();
  return { url, publishableKey };
}

export function isSupabaseConfigured(): boolean {
  return Boolean(env.NEXT_PUBLIC_SUPABASE_URL && env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY);
}

/**
 * Session cookie options shared by browser, server and proxy clients.
 *
 * NOTE: @supabase/ssr session cookies are NOT HttpOnly. The browser client reads them
 * to attach the bearer token to API and collaboration requests, so JavaScript on this
 * origin can read them. This is why the strict CSP matters. Tokens are never written to
 * localStorage, React props or HTML.
 */
export const supabaseCookieOptions: CookieOptionsWithName = {
  path: "/",
  sameSite: "lax",
  secure: new URL(env.NEXT_PUBLIC_SITE_URL).protocol === "https:",
};
