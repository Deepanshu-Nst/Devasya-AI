"use client";

import { useEffect, useState, useSyncExternalStore } from "react";

import { createVoiceSession } from "@/lib/api/voice";
import { env } from "@/lib/env";

import { VoiceSessionController } from "./session-controller";
import type { TalkState } from "./state";

/** One controller per workspace scope; unmounting (route change, switch) ends the session. */
export function useTalkSession(workspaceId: string): {
  controller: VoiceSessionController;
  state: TalkState;
} {
  const [controller] = useState(
    () =>
      new VoiceSessionController({
        workspaceId,
        apiBase: env.NEXT_PUBLIC_API_BASE_URL,
        workletUrl: "/worklets/capture-processor.js",
        createSession: (mode, conversationId) =>
          createVoiceSession(workspaceId, { mode, conversationId }),
      }),
  );
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot,
    controller.getSnapshot,
  );
  useEffect(() => () => controller.stop(), [controller]);
  return { controller, state };
}
