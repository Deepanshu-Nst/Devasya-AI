/**
 * Delete the IndexedDB document caches. The editor feature owns the implementation
 * (contract section 6); it is loaded on demand so the shell does not bundle the editor.
 */
export async function clearOfflineDocumentCache(): Promise<void> {
  // Ask keeps no storage (drafts live in component state); stop any stream still running
  // so an answer can never arrive for the next user.
  const ask = await import("@/features/ask/active-streams");
  ask.abortAllAskStreams();
  // A live voice session holds the microphone: end it (socket, tracks, audio context) first.
  const voice = await import("@/features/talk/session-registry");
  voice.endAllVoiceSessions();
  const editor = await import("@/features/editor");
  await editor.clearOfflineDocuments();
}
