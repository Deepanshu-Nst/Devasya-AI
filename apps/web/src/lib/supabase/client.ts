import { createBrowserClient } from "@supabase/ssr";
import type { SupabaseClient } from "@supabase/supabase-js";

import { getSupabaseConfig, supabaseCookieOptions } from "./config";

let client: SupabaseClient | undefined;

/** Browser Supabase client (singleton). Session lives in cookies managed by @supabase/ssr. */
export function getBrowserSupabase(): SupabaseClient {
  if (!client) {
    const { url, publishableKey } = getSupabaseConfig();
    client = createBrowserClient(url, publishableKey, {
      cookieOptions: supabaseCookieOptions,
      auth: { flowType: "pkce" },
    });
  }
  return client;
}
