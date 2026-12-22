/**
 * WebSocket upgrade Origin check. Browsers always send Origin; a missing Origin is
 * rejected too, so only allow-listed web origins can open a socket.
 */
export function isOriginAllowed(origin: string | undefined, allowed: readonly string[]): boolean {
  if (origin === undefined || origin.length === 0) return false;
  return allowed.includes(origin);
}
