import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { SessionProvider } from "@/features/auth/session-provider";
import { AppShell } from "@/features/shell/app-shell";
import { WorkspaceProvider } from "@/features/workspace/workspace-provider";
import { userFromClaims } from "@/lib/auth/claims";
import { createSupabaseServerClient } from "@/lib/supabase/server";

/**
 * Authenticated area. The proxy already redirects anonymous requests; this re-verifies the
 * session server-side with getClaims() (JWT signature checked against the JWKS) and never
 * trusts getSession() data.
 */
export default async function AppLayout({ children }: { children: ReactNode }) {
  const supabase = await createSupabaseServerClient();
  const { data, error } = await supabase.auth.getClaims();
  const user = error ? null : userFromClaims(data?.claims);
  if (!user) redirect("/sign-in?notice=session-expired");

  return (
    <SessionProvider user={user}>
      <WorkspaceProvider>
        <AppShell>{children}</AppShell>
      </WorkspaceProvider>
    </SessionProvider>
  );
}
