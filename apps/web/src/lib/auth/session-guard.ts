import type { QueryClient } from "@tanstack/react-query";

export type AuthEventName =
  | "INITIAL_SESSION"
  | "SIGNED_IN"
  | "SIGNED_OUT"
  | "TOKEN_REFRESHED"
  | "USER_UPDATED"
  | "PASSWORD_RECOVERY"
  | "MFA_CHALLENGE_VERIFIED";

export interface SessionGuardDeps {
  queryClient: QueryClient;
  clearOfflineDocuments: () => Promise<void>;
  /** The user id the server verified for this page load. */
  initialUserId: string;
  onSignedOut: () => void;
  onUserChanged: () => void;
  onClearError?: (error: unknown) => void;
}

/**
 * Keeps per-user client state honest. On sign-out, or when the browser session belongs
 * to a different user than the one the cache was filled for, the TanStack Query cache and
 * the offline document cache are wiped before anything else can read them.
 */
export function createSessionGuard(deps: SessionGuardDeps) {
  let currentUserId: string | null = deps.initialUserId;

  async function clearAll(): Promise<void> {
    deps.queryClient.clear();
    try {
      await deps.clearOfflineDocuments();
    } catch (error) {
      deps.onClearError?.(error);
    }
  }

  return {
    async handle(event: AuthEventName | string, sessionUserId: string | null): Promise<void> {
      if (event === "SIGNED_OUT" || sessionUserId === null) {
        if (event !== "SIGNED_OUT") return; // e.g. INITIAL_SESSION without a session yet
        currentUserId = null;
        await clearAll();
        deps.onSignedOut();
        return;
      }
      if (currentUserId !== null && sessionUserId !== currentUserId) {
        currentUserId = sessionUserId;
        await clearAll();
        deps.onUserChanged();
        return;
      }
      currentUserId = sessionUserId;
    },
    /** Explicit sign-out initiated by this tab. */
    async signOutLocalState(): Promise<void> {
      currentUserId = null;
      await clearAll();
    },
  };
}

export type SessionGuard = ReturnType<typeof createSessionGuard>;
