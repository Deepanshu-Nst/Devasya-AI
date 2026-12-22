/**
 * Live voice sessions register a stop function so sign-out and workspace switches can end
 * them from outside React. Kept tiny and dependency-free on purpose (imported by the shell).
 */
const active = new Set<() => void>();

export function registerVoiceSession(stop: () => void): () => void {
  active.add(stop);
  return () => active.delete(stop);
}

/** Closes sockets, stops microphone tracks and closes audio contexts of every session. */
export function endAllVoiceSessions(): void {
  for (const stop of [...active]) stop();
}
