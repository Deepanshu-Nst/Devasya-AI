import { getBrowserSupabase } from "./client";

/** Current access token from the browser session (refreshed by supabase-js when due). */
export async function getAccessToken(): Promise<string> {
  const { data } = await getBrowserSupabase().auth.getSession();
  const token = data.session?.access_token;
  if (!token) throw new Error("No active session");
  return token;
}
