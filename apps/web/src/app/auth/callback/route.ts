import { NextResponse, type NextRequest } from "next/server";

import { safeNextPath } from "@/lib/auth/safe-redirect";
import { env } from "@/lib/env";
import { createSupabaseServerClient } from "@/lib/supabase/server";

const SITE_ORIGIN = new URL(env.NEXT_PUBLIC_SITE_URL).origin;

function failure(code: string): NextResponse {
  const url = new URL("/sign-in", SITE_ORIGIN);
  url.searchParams.set("error", code);
  return NextResponse.redirect(url);
}

/** OAuth (PKCE) landing point: exchanges `code` for a session cookie, then redirects. */
export async function GET(request: NextRequest): Promise<NextResponse> {
  const { searchParams } = request.nextUrl;

  // The provider reported an error (e.g. the user cancelled). Never echo its text.
  if (searchParams.get("error")) return failure("access_denied");

  const code = searchParams.get("code");
  if (!code) return failure("missing_code");

  try {
    const supabase = await createSupabaseServerClient();
    const { error } = await supabase.auth.exchangeCodeForSession(code);
    if (error) return failure("exchange_failed");
  } catch {
    return failure("exchange_failed");
  }

  const next = safeNextPath(searchParams.get("next"));
  return NextResponse.redirect(new URL(next, SITE_ORIGIN));
}
