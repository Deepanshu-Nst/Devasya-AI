import { useCallback, useSyncExternalStore } from "react";

const storageKey = (userId: string) => `devasya:onboarding-dismissed:${userId}`;
const listeners = new Set<() => void>();
/** Fallback when storage is unavailable, so dismissing still works for this visit. */
const dismissedThisVisit = new Set<string>();

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function readOnboardingDismissed(userId: string, storage: Storage | undefined): boolean {
  try {
    return storage?.getItem(storageKey(userId)) === "1";
  } catch {
    return false;
  }
}

export function writeOnboardingDismissed(userId: string, storage: Storage | undefined): void {
  try {
    storage?.setItem(storageKey(userId), "1");
  } catch {
    // Storage unavailable: the panel is hidden for this visit only.
  }
}

/**
 * Whether this user dismissed the first-run panel (stored per user in this browser).
 * Reported as dismissed during SSR so the panel never flashes before hydration.
 */
export function useOnboardingDismissed(userId: string): [boolean, () => void] {
  const dismissed = useSyncExternalStore(
    subscribe,
    () => readOnboardingDismissed(userId, window.localStorage) || dismissedThisVisit.has(userId),
    () => true,
  );
  const dismiss = useCallback(() => {
    dismissedThisVisit.add(userId);
    writeOnboardingDismissed(userId, window.localStorage);
    for (const listener of listeners) listener();
  }, [userId]);
  return [dismissed, dismiss];
}
