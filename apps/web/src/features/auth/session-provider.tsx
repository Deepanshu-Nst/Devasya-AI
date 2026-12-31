"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useMemo, type ReactNode } from "react";

import { clearOfflineDocumentCache } from "@/lib/auth/clear-user-data";
import { createSessionGuard, type SessionGuard } from "@/lib/auth/session-guard";
import { getBrowserSupabase } from "@/lib/supabase/client";

/** Display data taken from verified JWT claims. Never used for authorisation. */
export interface SessionUser {
  id: string;
  email: string | null;
  displayName: string | null;
  avatarUrl: string | null;
}

interface SessionContextValue {
  user: SessionUser;
  /** Clear every per-user client cache (call before navigating to /auth/sign-out). */
  clearLocalUserData: () => Promise<void>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

export function SessionProvider({ user, children }: { user: SessionUser; children: ReactNode }) {
  const queryClient = useQueryClient();
  const router = useRouter();

  const guard: SessionGuard = useMemo(
    () =>
      createSessionGuard({
        queryClient,
        clearOfflineDocuments: clearOfflineDocumentCache,
        initialUserId: user.id,
        onSignedOut: () => router.replace("/sign-in"),
        onUserChanged: () => router.refresh(),
      }),
    [queryClient, router, user.id],
  );

  useEffect(() => {
    const { data } = getBrowserSupabase().auth.onAuthStateChange((event, session) => {
      // Do not await Supabase calls inside this callback (auth-js deadlock guidance).
      void guard.handle(event, session?.user.id ?? null);
    });
    return () => data.subscription.unsubscribe();
  }, [guard]);

  const value = useMemo<SessionContextValue>(
    () => ({ user, clearLocalUserData: () => guard.signOutLocalState() }),
    [user, guard],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside <SessionProvider>");
  return value;
}

export function useSessionUser(): SessionUser {
  return useSession().user;
}
