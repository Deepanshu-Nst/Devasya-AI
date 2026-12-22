/** Aborts in-flight Ask streams (sign-out / user change). */
const active = new Set<AbortController>();

export function registerStream(controller: AbortController): () => void {
  active.add(controller);
  return () => active.delete(controller);
}

export function abortAllAskStreams(): void {
  for (const controller of active) controller.abort();
  active.clear();
}
