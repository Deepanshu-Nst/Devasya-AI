import type { SessionProblem } from "./state";

export const PROBLEM_TEXT: Record<SessionProblem, { title: string; detail: string }> = {
  "mic-denied": {
    title: "Microphone access was blocked",
    detail:
      "Allow microphone access for this site in your browser's address bar or site settings, then press Start voice session again. Devasya never listens without your permission.",
  },
  "no-device": {
    title: "No microphone was found",
    detail:
      "Connect a microphone or choose an input device in your system settings, then try again.",
  },
  unsupported: {
    title: "This browser cannot capture audio",
    detail:
      "Voice needs microphone and AudioWorklet support. Use a current version of Chrome, Edge, Firefox or Safari over HTTPS or localhost.",
  },
  "not-configured": {
    title: "Voice is not configured on this server",
    detail: "An administrator needs to enable speech recognition and speech synthesis for the API.",
  },
  "connection-failed": {
    title: "Could not connect to the voice service",
    detail:
      "The voice session could not be established or was lost. The microphone has been turned off. You can start a new session.",
  },
  "session-ended": {
    title: "The voice session ended",
    detail: "The microphone has been turned off. Start a new session to continue.",
  },
  busy: {
    title: "Voice is busy right now",
    detail:
      "Too many voice sessions were started in a short time, or one is still open in another tab. Close other voice sessions and try again in a minute.",
  },
  "mic-failed": {
    title: "The microphone stopped working",
    detail:
      "The microphone could not be opened or was disconnected. It has been turned off. Check your input device and start again.",
  },
};

const END_REASON_TEXT: Record<string, string> = {
  idle_timeout: "The session ended because nobody spoke for a while.",
  session_timeout: "The session reached its maximum length.",
  token_expired: "Your sign-in expired. Reload the page and start again.",
  access_revoked: "You no longer have access to this workspace.",
};

export function endReasonText(reason: string | null): string | null {
  return reason ? (END_REASON_TEXT[reason] ?? null) : null;
}

export const MISSING_TEXT: Record<string, string> = {
  asr: "Speech recognition is not configured.",
  tts: "Speech synthesis is not configured.",
};

export function describeMissing(entry: string): string {
  return MISSING_TEXT[entry] ?? `Missing: ${entry}`;
}
