import { env } from "@/lib/env";
import { getBrowserSupabase } from "@/lib/supabase/client";

/** Absolute callback URL registered in Supabase (Redirect URLs) for this site. */
export function buildOAuthRedirectTo(nextPath: string): string {
  const url = new URL("/auth/callback", env.NEXT_PUBLIC_SITE_URL);
  url.searchParams.set("next", nextPath);
  return url.toString();
}

/** Start Google OAuth with PKCE. Resolves with an error message, or null when redirecting. */
export async function startGoogleSignIn(nextPath: string): Promise<string | null> {
  const { error } = await getBrowserSupabase().auth.signInWithOAuth({
    provider: "google",
    options: { redirectTo: buildOAuthRedirectTo(nextPath) },
  });
  return error ? "Could not start Google sign-in. Please try again." : null;
}
