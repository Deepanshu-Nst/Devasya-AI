import { useSyncExternalStore } from "react";

const subscribe = (): (() => void) => () => {};

/** False during SSR and hydration, true afterwards. Avoids hydration mismatches. */
export function useMounted(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => true,
    () => false,
  );
}

/** True on Apple platforms (for showing the ⌘ key). False during SSR. */
export function useIsApplePlatform(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => /Mac|iPhone|iPad|iPod/.test(navigator.platform),
    () => false,
  );
}
