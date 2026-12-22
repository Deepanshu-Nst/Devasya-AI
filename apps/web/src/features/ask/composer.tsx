"use client";

import { Mic, Paperclip, SendHorizontal, Square, X } from "lucide-react";
import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ChangeEvent,
  type KeyboardEvent,
  type RefObject,
} from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";
import { Tooltip, TooltipContent, TooltipTrigger } from "@devasya/ui/components/tooltip";
import { cn } from "@devasya/ui/lib/utils";

import { MAX_CAPTURE_CHARS } from "@/lib/api/captures";

import { MAX_TASK_CHARS } from "../delegate/messages";
import { CAPTURE_FILE_ACCEPT } from "../inbox/capture";
import { VoiceLevel } from "../talk/mic-indicator";
import type { TalkState } from "../talk/state";
import { EMPTY_TASK, NOTHING_TO_SAVE, routeMessage, type RoutedMessage } from "./route-message";
import { ASK_MAX_QUESTION_CHARS } from "./use-ask-controller";

export const HINTS = {
  capture: "Devasya will save this as a page",
  task: "Devasya will start a task and ask before changing anything",
} as const;
export const VOICE_NOT_SET_UP = "Voice isn't set up on this server";

const MAX_TEXTAREA_PX = 224;
/** Length counters appear only from this share of the limit. */
const NEAR_LIMIT = 0.9;

export interface ComposerVoice {
  /** null while the server's answer is unknown. */
  available: boolean | null;
  reason: string | null;
  open: boolean;
  state: TalkState;
  problem: string | null;
  start: () => void;
  end: () => void;
  stopSpeaking: () => void;
}

export interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  textareaRef?: RefObject<HTMLTextAreaElement | null>;
  lastAnswer: string | null;
  streaming: boolean;
  /** A save or a task is being started. */
  busy: boolean;
  error: string | null;
  onError: (message: string | null) => void;
  onStop: () => void;
  onAsk: (question: string) => void;
  onCapture: (content: string, text: string) => Promise<boolean>;
  onTask: (text: string, request: string) => Promise<boolean>;
  onAttach: (file: File) => Promise<boolean>;
  /** Why files can't be attached, or null. */
  attachBlocked: string | null;
  voice: ComposerVoice;
  placeholder?: string;
}

function limitFor(route: RoutedMessage, text: string): { length: number; max: number } {
  if (route.kind === "ask") return { length: route.question.length, max: ASK_MAX_QUESTION_CHARS };
  if (route.kind === "capture") {
    return { length: route.useLastAnswer ? 0 : text.length, max: MAX_CAPTURE_CHARS };
  }
  return { length: text.length, max: MAX_TASK_CHARS };
}

const fmt = (n: number) => n.toLocaleString("en-US");

/**
 * The one chat input: type, attach a text file, talk, send. Most messages get an answer;
 * a message that reads like "save …" or "update the … page" is saved or started as a task,
 * and a hint says so before sending, with a one-click way back to a normal answer.
 */
export function Composer({
  value,
  onChange,
  textareaRef,
  lastAnswer,
  streaming,
  busy,
  error,
  onError,
  onStop,
  onAsk,
  onCapture,
  onTask,
  onAttach,
  attachBlocked,
  voice,
  placeholder = "Message Devasya…",
}: ComposerProps) {
  const [forceAsk, setForceAsk] = useState(false);
  const ownRef = useRef<HTMLTextAreaElement | null>(null);
  const ref = textareaRef ?? ownRef;
  const fileRef = useRef<HTMLInputElement>(null);
  const hintId = useId();
  const counterId = useId();
  const errorId = useId();

  const trimmed = value.trim();
  const detected = trimmed ? routeMessage(trimmed, { lastAnswer }) : null;
  const route: RoutedMessage | null =
    detected && forceAsk ? { kind: "ask", question: trimmed } : detected;
  const limit = route ? limitFor(route, trimmed) : { length: 0, max: ASK_MAX_QUESTION_CHARS };
  const tooLong = limit.length > limit.max;
  const nearLimit = limit.length >= limit.max * NEAR_LIMIT;
  const canSend = route !== null && !streaming && !busy && !tooLong;
  const hint = detected && detected.kind !== "ask" && !forceAsk ? HINTS[detected.kind] : null;

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, MAX_TEXTAREA_PX)}px`;
  }, [value, ref, voice.open]);

  function change(next: string) {
    onChange(next);
    if (next.trim() === "") setForceAsk(false);
    if (error) onError(null);
  }

  async function submit() {
    if (!canSend || !route) return;
    if (route.kind === "ask") {
      if (!route.question) return;
      onAsk(route.question);
      change("");
      return;
    }
    if (route.kind === "capture") {
      if (!route.content) {
        onError(NOTHING_TO_SAVE);
        return;
      }
      if (await onCapture(route.content, trimmed)) change("");
      return;
    }
    if (!route.request) {
      onError(EMPTY_TASK);
      return;
    }
    if (await onTask(trimmed, route.request)) change("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit();
    }
  }

  async function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) await onAttach(file);
  }

  const describedBy = [hint ? hintId : null, nearLimit ? counterId : null, error ? errorId : null]
    .filter(Boolean)
    .join(" ");

  return (
    <form
      aria-label="Message Devasya"
      data-testid="chat-composer"
      className="flex flex-col gap-1.5"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      {hint && !voice.open ? (
        <p
          id={hintId}
          data-testid="composer-hint"
          data-route={detected?.kind}
          className="text-muted-foreground px-3 text-xs"
        >
          {hint} ·{" "}
          <button
            type="button"
            data-testid="composer-just-ask"
            onClick={() => {
              setForceAsk(true);
              ref.current?.focus();
            }}
            className="text-accent focus-visible:ring-ring rounded-sm font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-2"
          >
            Just ask instead
          </button>
        </p>
      ) : null}

      <div className="bg-surface focus-within:ring-ring flex flex-col gap-1 rounded-2xl border p-2 shadow-xs focus-within:ring-2">
        {voice.open ? (
          <VoiceBar voice={voice} />
        ) : (
          <textarea
            ref={ref}
            aria-label="Message"
            data-testid="composer-input"
            aria-describedby={describedBy || undefined}
            aria-invalid={tooLong}
            value={value}
            onChange={(event) => change(event.target.value)}
            onKeyDown={onKeyDown}
            rows={1}
            placeholder={placeholder}
            className="placeholder:text-muted-foreground max-h-56 min-h-10 w-full resize-none bg-transparent px-2 py-2 text-sm outline-none"
          />
        )}
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1">
            <input
              ref={fileRef}
              type="file"
              accept={CAPTURE_FILE_ACCEPT}
              className="sr-only"
              tabIndex={-1}
              aria-hidden="true"
              data-testid="composer-file"
              onChange={(event) => void onFile(event)}
            />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={
                attachBlocked ? `Attach a file: ${attachBlocked}` : "Attach a text or Markdown file"
              }
              title={attachBlocked ?? "Attach a text or Markdown file (up to 1 MB)"}
              disabled={attachBlocked !== null || busy || voice.open}
              data-testid="composer-attach"
              onClick={() => fileRef.current?.click()}
            >
              <Paperclip aria-hidden="true" />
            </Button>
            {voice.open ? null : <MicButton voice={voice} disabled={streaming || busy} />}
          </div>
          <div className="flex items-center gap-2">
            {nearLimit && !voice.open ? (
              <span
                id={counterId}
                aria-live="polite"
                data-testid="composer-counter"
                className={cn("text-xs", tooLong ? "text-destructive" : "text-muted-foreground")}
              >
                {tooLong ? "Too long: " : ""}
                {fmt(limit.length)} / {fmt(limit.max)}
              </span>
            ) : null}
            {streaming ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={onStop}
                data-testid="ask-stop"
              >
                <Square aria-hidden="true" /> Stop
              </Button>
            ) : voice.open ? null : (
              <Button
                type="submit"
                size="icon"
                disabled={!canSend}
                aria-label={busy ? "Working" : "Send"}
                data-testid="ask-send"
              >
                {busy ? <Spinner label="Working" /> : <SendHorizontal aria-hidden="true" />}
              </Button>
            )}
          </div>
        </div>
      </div>

      {error ? (
        <p
          id={errorId}
          role="alert"
          data-testid="composer-error"
          className="text-destructive px-3 text-sm"
        >
          {error}
        </p>
      ) : null}
      {voice.problem && !voice.open ? (
        <p role="alert" data-testid="voice-problem" className="text-destructive px-3 text-sm">
          {voice.problem}
        </p>
      ) : null}
    </form>
  );
}

function MicButton({ voice, disabled }: { voice: ComposerVoice; disabled: boolean }) {
  if (voice.available === true) {
    return (
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label="Talk to Devasya"
        title="Talk to Devasya"
        data-testid="composer-mic"
        disabled={disabled}
        onClick={voice.start}
      >
        <Mic aria-hidden="true" />
      </Button>
    );
  }
  const label =
    voice.available === null ? "Checking whether voice is available…" : VOICE_NOT_SET_UP;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        {/* A disabled button gets no pointer events, so the wrapper carries the tooltip. */}
        <span
          role="button"
          tabIndex={0}
          aria-disabled="true"
          aria-label={label}
          data-testid="composer-mic"
          data-available="false"
          className="focus-visible:ring-ring inline-flex rounded-md outline-none focus-visible:ring-2"
        >
          <Button
            type="button"
            variant="ghost"
            size="icon"
            disabled
            aria-hidden="true"
            tabIndex={-1}
          >
            <Mic aria-hidden="true" />
          </Button>
        </span>
      </TooltipTrigger>
      <TooltipContent data-testid="composer-mic-reason">
        {label}
        {voice.available === false && voice.reason ? `. ${voice.reason}` : null}
      </TooltipContent>
    </Tooltip>
  );
}

function voiceStatusText(state: TalkState): string {
  switch (state.status) {
    case "requesting-mic":
      return "Waiting for microphone permission…";
    case "connecting":
      return "Connecting…";
    case "reconnecting":
      return "Connection lost. Reconnecting…";
    case "stopping":
      return "Ending…";
    case "idle":
      return "Voice is off";
    case "live":
      if (state.muted) return "Muted";
      if (state.phase === "thinking") return "Thinking…";
      if (state.phase === "speaking") return "Speaking…";
      return "Listening…";
  }
}

function VoiceBar({ voice }: { voice: ComposerVoice }) {
  const { state } = voice;
  const current = state.turns.find((turn) => turn.turnId === state.currentTurnId) ?? null;
  const transcript = state.partial || current?.userText || "";
  const canInterrupt =
    state.status === "live" && (state.phase !== "listening" || state.currentTurnId !== null);
  const notice = state.notices.at(-1);
  return (
    <div
      data-testid="voice-bar"
      data-status={state.status}
      data-phase={state.phase}
      className="flex min-h-10 flex-col gap-1 px-2 py-1"
    >
      <div className="flex items-center gap-3">
        <VoiceLevel state={state} />
        <div className="flex min-w-0 flex-1 flex-col">
          <p role="status" data-testid="voice-status" className="text-sm font-medium">
            {voiceStatusText(state)}
          </p>
          {transcript ? (
            <p
              data-testid="voice-partial"
              aria-live="polite"
              className="text-muted-foreground truncate text-sm italic"
            >
              {transcript}
            </p>
          ) : null}
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={!canInterrupt}
          onClick={voice.stopSpeaking}
          data-testid="voice-stop-speaking"
        >
          <Square aria-hidden="true" /> Stop speaking
        </Button>
        <Button type="button" variant="ghost" size="sm" onClick={voice.end} data-testid="voice-end">
          <X aria-hidden="true" /> End
        </Button>
      </div>
      {notice ? (
        <p
          data-testid="voice-notice"
          data-tone={notice.tone}
          className="text-muted-foreground text-xs"
        >
          {notice.text}
        </p>
      ) : null}
    </div>
  );
}
