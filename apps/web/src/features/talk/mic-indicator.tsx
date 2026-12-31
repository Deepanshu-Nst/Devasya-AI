import { Mic, MicOff } from "lucide-react";

import { cn } from "@devasya/ui/lib/utils";

import type { TalkState } from "./state";

export type MicIndicatorState = "off" | "listening" | "muted" | "waiting";

/** What the microphone is really doing, in one word. */
export function micIndicatorState(state: TalkState): MicIndicatorState {
  if (state.status !== "live" && state.status !== "reconnecting") return "off";
  if (state.muted) return "muted";
  if (state.inputMode === "push-to-talk" && !state.pttHeld) return "waiting";
  return "listening";
}

const COPY: Record<MicIndicatorState, { title: string; detail: string }> = {
  off: { title: "Microphone is off", detail: "Nothing is being recorded or sent." },
  listening: {
    title: "Microphone is ON. Devasya is listening",
    detail: "Your voice is being streamed to the voice service while this is shown.",
  },
  muted: {
    title: "Microphone muted",
    detail: "The session is open but no audio is sent. Unmute to talk.",
  },
  waiting: {
    title: "Microphone is open, not sending",
    detail: "Hold Space or the talk button. Audio is only sent while you hold it.",
  },
};

export function MicIndicator({ state }: { state: TalkState }) {
  const kind = micIndicatorState(state);
  const copy = COPY[kind];
  const Icon = kind === "listening" ? Mic : MicOff;
  return (
    <section
      aria-label="Microphone status"
      data-testid="mic-indicator"
      data-state={kind}
      data-speaking={kind === "listening" && state.localSpeaking ? "true" : "false"}
      className={cn(
        "flex items-center gap-4 rounded-lg border p-4",
        kind === "listening" && "border-red-500/60 bg-red-500/10",
        kind === "waiting" && "border-amber-500/60 bg-amber-500/10",
        (kind === "off" || kind === "muted") && "bg-surface-muted",
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          "relative flex size-12 shrink-0 items-center justify-center rounded-full",
          kind === "listening" ? "bg-red-600 text-white" : "bg-muted text-muted-foreground",
        )}
      >
        {kind === "listening" ? (
          <span className="absolute inset-0 animate-ping rounded-full bg-red-500/40 motion-reduce:hidden" />
        ) : null}
        <Icon className="relative size-6" />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <p role="status" className="text-sm font-semibold">
          {copy.title}
        </p>
        <p className="text-muted-foreground text-xs">{copy.detail}</p>
        {kind === "listening" ? (
          <div
            role="meter"
            aria-label="Microphone level"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(state.level * 100)}
            className="bg-muted mt-1 h-2 w-full max-w-xs overflow-hidden rounded-full"
          >
            <div
              className={cn(
                "h-full transition-[width]",
                state.localSpeaking ? "bg-red-600" : "bg-red-400",
              )}
              style={{ width: `${Math.round(state.level * 100)}%` }}
            />
          </div>
        ) : null}
      </div>
    </section>
  );
}

/** Compact form for the chat composer: a status dot plus the live input level. */
export function VoiceLevel({ state }: { state: TalkState }) {
  const kind = micIndicatorState(state);
  const level = kind === "listening" ? Math.round(state.level * 100) : 0;
  return (
    <span
      data-testid="mic-indicator"
      data-state={kind}
      data-speaking={kind === "listening" && state.localSpeaking ? "true" : "false"}
      className="flex items-center gap-2"
    >
      <span
        aria-hidden="true"
        className={cn(
          "relative flex size-7 shrink-0 items-center justify-center rounded-full",
          kind === "listening" ? "bg-red-600 text-white" : "bg-muted text-muted-foreground",
        )}
      >
        {kind === "listening" ? (
          <span className="absolute inset-0 animate-ping rounded-full bg-red-500/40 motion-reduce:hidden" />
        ) : null}
        {kind === "listening" ? (
          <Mic className="relative size-3.5" />
        ) : (
          <MicOff className="relative size-3.5" />
        )}
      </span>
      <span className="sr-only">{COPY[kind].title}</span>
      <span
        role="meter"
        aria-label="Microphone level"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={level}
        className="bg-muted h-1.5 w-12 overflow-hidden rounded-full"
      >
        <span
          className={cn(
            "block h-full transition-[width]",
            state.localSpeaking ? "bg-red-600" : "bg-red-400",
          )}
          style={{ width: `${level}%` }}
        />
      </span>
    </span>
  );
}
