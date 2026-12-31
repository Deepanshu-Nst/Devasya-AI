import { NextResponse, type NextRequest } from "next/server";

import { isSameOriginRequest } from "@/lib/auth/same-origin";
import { env } from "@/lib/env";
import { createSupabaseServerClient } from "@/lib/supabase/server";

const SITE_ORIGIN = new URL(env.NEXT_PUBLIC_SITE_URL).origin;

/** Sign out the current session. POST only, same-origin only (CSRF guard). */
export async function POST(request: NextRequest): Promise<NextResponse> {
  if (!isSameOriginRequest(request.headers, [SITE_ORIGIN, request.nextUrl.origin])) {
    return NextResponse.json({ error: "forbidden" }, { status: 403 });
  }
  try {
    const supabase = await createSupabaseServerClient();
    await supabase.auth.signOut({ scope: "local" });
  } catch {
    // Cookies are cleared by the client on a best-effort basis; still leave the app.
  }
  // 303 turns the POST into a GET of /sign-in.
  return NextResponse.redirect(new URL("/sign-in", SITE_ORIGIN), 303);
}

export function GET(): NextResponse {
  return new NextResponse(null, { status: 405, headers: { Allow: "POST" } });
}
