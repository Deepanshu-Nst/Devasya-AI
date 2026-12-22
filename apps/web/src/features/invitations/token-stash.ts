/**
 * The invitation token lives in the URL fragment (`/invite#token=...`) so it never reaches
 * server logs. The fragment does not survive the sign-in round trip, so it is kept in
 * sessionStorage (per tab, cleared when the tab closes) and removed once used.
 */
const STASH_KEY = "devasya:invite-token";
const MAX_TOKEN_LENGTH = 512;

/** Reads `token` from a location hash such as `#token=abc`. Returns null if absent/invalid. */
export function tokenFromHash(hash: string): string | null {
  const params = new URLSearchParams(hash.startsWith("#") ? hash.slice(1) : hash);
  const token = params.get("token")?.trim();
  return token && token.length <= MAX_TOKEN_LENGTH ? token : null;
}

export function stashToken(token: string, storage: Storage | undefined): void {
  try {
    storage?.setItem(STASH_KEY, token);
  } catch {
    // Storage unavailable: the user can open the link again after signing in.
  }
}

export function readStashedToken(storage: Storage | undefined): string | null {
  try {
    return storage?.getItem(STASH_KEY) ?? null;
  } catch {
    return null;
  }
}

export function clearStashedToken(storage: Storage | undefined): void {
  try {
    storage?.removeItem(STASH_KEY);
  } catch {
    // Nothing to clear.
  }
}
