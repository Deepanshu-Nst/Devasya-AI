"use client";

import { ArrowUp, ChevronDown, Globe, Mic, Paperclip, PenLine, Square, X } from "lucide-react";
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

import type { AskStyle } from "@/lib/api/ask";
import { MAX_CAPTURE_CHARS } from "@/lib/api/captures";

import { MAX_TASK_CHARS } from "../delegate/messages";
import { CAPTURE_FILE_ACCEPT } from "../inbox/capture";
import { VoiceLevel } from "../talk/mic-indicator";
import type { TalkState } from "../talk/state";
import { ChoiceMenu } from "./choice-menu";
import { STYLE_OPTIONS } from "./preferences";
import { EMPTY_TASK, interpretMessage, NOTHING_TO_SAVE, type RoutedMessage } from "./route-message";
import { ASK_MAX_QUESTION_CHARS } from "./use-ask-controller";

export const HINTS = {
  capture: "Devasya will save this as a page",
  task: "Devasya will start a task and ask before changing anything",
} as const;
export const VOICE_NOT_SET_UP = "Voice isn't set up on this server";
export const WEB_SEARCH_NOT_SET_UP = "Web search isn't set up on this server";
export const CONFIRM_TASK = "This task may remove or move content. Start it?";
export const VOICE_CONFIRM = {
  capture: "Save this as a page?",
  task: "Start this task?",
  ask: "This reads like a question now.",
} as const;

const MAX_TEXTAREA_PX = 224;
/** Attach and mic: quiet round icon buttons inside the bottom left of the box. */
const TOOL_BUTTON = "text-muted-foreground hover:text-foreground size-8 rounded-full";
/** Web search and writing style: quiet pills beside attach and mic. */
const TOOL_PILL =
  "text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-ring inline-flex h-8 items-center gap-1.5 rounded-full px-2.5 text-[0.8125rem] font-medium transition-colors outline-none focus-visible:ring-2 disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0";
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
  /** A spoken save or task waiting for the user to confirm (or correct) it. */
  confirmation?: VoiceConfirmationView | null;
}

export interface VoiceConfirmationView {
  utteranceId: string;
  /** What speech recognition heard, unchanged. */
  transcript: string;
  /** Runs the (corrected) text: routed again, then saved or started. */
  confirm: (text: string) => void;
  /** Answers the (corrected) text instead. */
  answerInstead: (text: string) => void;
  cancel: () => void;
}

/** The "Web search" toggle: on/off, and whether the server can search the web at all. */
export interface ComposerWebSearch {
  enabled: boolean;
  /** null while the server's answer is unknown. */
  available: boolean | null;
  reason: string | null;
  onToggle: (enabled: boolean) => void;
}

export interface ComposerStyle {
  value: AskStyle;
  onChange: (value: AskStyle) => void;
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
  /** Shown when set: the web search toggle inside the box. */
  webSearch?: ComposerWebSearch;
  /** Shown when set: the writing style selector inside the box. */
  answerStyle?: ComposerStyle;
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
 * A typed task with destructive wording (delete, move, rename…) waits for "Start task";
 * a spoken save or task always waits for a confirm (see `VoiceConfirm`).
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
  webSearch,
  answerStyle,
  placeholder = "Message Devasya…",
}: ComposerProps) {
  const [forceAsk, setForceAsk] = useState(false);
  /** The exact text of a destructive task waiting for "Start task". */
  const [confirming, setConfirming] = useState<string | null>(null);
  const ownRef = useRef<HTMLTextAreaElement | null>(null);
  const ref = textareaRef ?? ownRef;
  const fileRef = useRef<HTMLInputElement>(null);
  const hintId = useId();
  const counterId = useId();
  const errorId = useId();

  const trimmed = value.trim();
  const interpreted = trimmed ? interpretMessage(trimmed, { lastAnswer }, "typed") : null;
  const detected = interpreted?.route ?? null;
  const route: RoutedMessage | null =
    detected && forceAsk ? { kind: "ask", question: trimmed } : detected;
  const limit = route ? limitFor(route, trimmed) : { length: 0, max: ASK_MAX_QUESTION_CHARS };
  const tooLong = limit.length > limit.max;
  const nearLimit = limit.length >= limit.max * NEAR_LIMIT;
  const canSend = route !== null && !streaming && !busy && !tooLong;
  const hint = detected && detected.kind !== "ask" && !forceAsk ? HINTS[detected.kind] : null;
  const askConfirm =
    confirming !== null &&
    confirming === trimmed &&
    !forceAsk &&
    route?.kind === "task" &&
    interpreted?.confirm === "destructive";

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
    // Destructive wording: only the "Start task" button starts it (Enter does not).
    if (interpreted?.confirm === "destructive") {
      setConfirming(trimmed);
      return;
    }
    if (await onTask(trimmed, route.request)) change("");
  }

  async function startConfirmed() {
    if (!askConfirm || !route || route.kind !== "task" || streaming || busy || tooLong) return;
    if (await onTask(trimmed, route.request)) {
      setConfirming(null);
      change("");
    }
  }

  function cancelConfirm() {
    setConfirming(null);
    ref.current?.focus();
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
      {voice.confirmation ? (
        <VoiceConfirm
          key={voice.confirmation.utteranceId}
          confirmation={voice.confirmation}
          lastAnswer={lastAnswer}
          busy={busy}
        />
      ) : null}
      {askConfirm && !voice.open ? (
        <div
          role="group"
          aria-label="Confirm task"
          data-testid="composer-confirm"
          className="animate-rise bg-surface-muted flex flex-col gap-2 rounded-2xl px-4 py-3 text-sm"
        >
          <p className="font-medium">{CONFIRM_TASK}</p>
          <p
            data-testid="composer-confirm-text"
            className="text-muted-foreground line-clamp-3 break-words whitespace-pre-wrap"
          >
            {trimmed}
          </p>
          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              disabled={busy || streaming}
              data-testid="composer-confirm-start"
              onClick={() => void startConfirmed()}
            >
              Start task
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              data-testid="composer-confirm-cancel"
              onClick={cancelConfirm}
            >
              Cancel
            </Button>
          </div>
        </div>
      ) : null}
      {hint && !voice.open && !askConfirm ? (
        <p
          id={hintId}
          data-testid="composer-hint"
          data-route={detected?.kind}
          className="animate-rise text-muted-foreground px-4 text-xs"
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

      <div
        data-testid="composer-box"
        className="bg-surface focus-within:border-border-strong flex flex-col gap-1 rounded-[1.75rem] border p-2 shadow-[0_1px_2px_rgb(0_0_0/0.04),0_8px_28px_-10px_rgb(0_0_0/0.14)] transition-[border-color,box-shadow] duration-200"
      >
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
            className="placeholder:text-muted-foreground max-h-56 min-h-11 w-full resize-none bg-transparent px-3 pt-2.5 pb-1 text-base leading-6 outline-none focus-visible:outline-none"
          />
        )}
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-0.5">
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
              className={TOOL_BUTTON}
              aria-label={attachBlocked ? `Attach a file: ${attachBlocked}` : "Attach a document"}
              title={
                attachBlocked ??
                "Attach a document: PDF, Word, text, Markdown, CSV or HTML (up to 10 MB)"
              }
              disabled={attachBlocked !== null || busy || voice.open}
              data-testid="composer-attach"
              onClick={() => fileRef.current?.click()}
            >
              <Paperclip aria-hidden="true" />
            </Button>
            {webSearch && !voice.open ? <WebSearchToggle webSearch={webSearch} /> : null}
            {answerStyle && !voice.open ? <StyleSelect answerStyle={answerStyle} /> : null}
            {voice.open ? null : <MicButton voice={voice} disabled={streaming || busy} />}
          </div>
          <div className="flex items-center gap-2.5">
            {trimmed && !streaming && !voice.open && !nearLimit ? (
              <span
                aria-hidden="true"
                data-testid="composer-keys"
                className="text-subtle-foreground text-2xs hidden select-none sm:inline"
              >
                <kbd className="font-sans font-medium">Enter</kbd> to send ·{" "}
                <kbd className="font-sans font-medium">Shift + Enter</kbd> for a new line
              </span>
            ) : null}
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
                className="rounded-full"
                onClick={onStop}
                data-testid="ask-stop"
              >
                <Square aria-hidden="true" /> Stop
              </Button>
            ) : voice.open ? null : (
              <Button
                type="submit"
                size="icon"
                className="group/send bg-foreground text-background hover:bg-foreground/85 disabled:bg-muted disabled:text-subtle-foreground size-8 rounded-full shadow-none active:scale-95 disabled:opacity-100"
                disabled={!canSend}
                aria-label={busy ? "Working" : "Send"}
                data-testid="ask-send"
              >
                {busy ? (
                  <Spinner label="Working" />
                ) : (
                  <ArrowUp className="size-4" strokeWidth={2.4} aria-hidden="true" />
                )}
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
          className="text-destructive px-4 text-sm"
        >
          {error}
        </p>
      ) : null}
      {voice.problem && !voice.open ? (
        <p role="alert" data-testid="voice-problem" className="text-destructive px-4 text-sm">
          {voice.problem}
        </p>
      ) : null}
    </form>
  );
}

function WebSearchToggle({ webSearch }: { webSearch: ComposerWebSearch }) {
  if (webSearch.available === true) {
    const on = webSearch.enabled;
    return (
      <button
        type="button"
        aria-pressed={on}
        aria-label="Web search"
        title={on ? "Web search is on" : "Search the web as well as your pages"}
        data-testid="composer-web-search"
        onClick={() => webSearch.onToggle(!on)}
        className={cn(
          TOOL_PILL,
          on && "bg-foreground/[0.07] text-foreground hover:bg-foreground/10",
          !on && "px-2",
        )}
      >
        <Globe aria-hidden="true" />
        {on ? <span className="hidden sm:inline">Web search</span> : null}
      </button>
    );
  }
  const label =
    webSearch.available === null
      ? "Checking whether web search is available…"
      : WEB_SEARCH_NOT_SET_UP;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          role="button"
          tabIndex={0}
          aria-disabled="true"
          aria-pressed={false}
          aria-label={`Web search: ${label}`}
          data-testid="composer-web-search"
          data-available="false"
          className="focus-visible:ring-ring inline-flex rounded-full outline-none focus-visible:ring-2"
        >
          <span aria-hidden="true" className={cn(TOOL_PILL, "px-2 opacity-50")}>
            <Globe />
          </span>
        </span>
      </TooltipTrigger>
      <TooltipContent data-testid="composer-web-search-reason">
        {label}
        {webSearch.available === false && webSearch.reason ? `. ${webSearch.reason}` : null}
      </TooltipContent>
    </Tooltip>
  );
}

function StyleSelect({ answerStyle }: { answerStyle: ComposerStyle }) {
  const current = STYLE_OPTIONS.find((o) => o.value === answerStyle.value) ?? STYLE_OPTIONS[0]!;
  const custom = current.value !== "default";
  return (
    <ChoiceMenu
      label="Writing style"
      value={answerStyle.value}
      options={STYLE_OPTIONS}
      onChange={answerStyle.onChange}
      side="top"
      testId="composer-style"
      triggerClassName={cn(
        TOOL_PILL,
        custom ? "bg-foreground/[0.07] text-foreground hover:bg-foreground/10" : "px-2",
      )}
    >
      <PenLine aria-hidden="true" />
      {custom ? <span className="hidden sm:inline">{current.label}</span> : null}
      <ChevronDown aria-hidden="true" className="-ml-0.5 !size-3 opacity-60" />
    </ChoiceMenu>
  );
}

function MicButton({ voice, disabled }: { voice: ComposerVoice; disabled: boolean }) {
  if (voice.available === true) {
    return (
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className={TOOL_BUTTON}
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
          className="focus-visible:ring-ring inline-flex rounded-full outline-none focus-visible:ring-2"
        >
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className={TOOL_BUTTON}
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

function voiceStatusText(state: TalkState, confirming = false): string {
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
      if (state.phase === "speaking") return "Speaking…";
      // A spoken save or task is waiting for the user, not for Devasya.
      if (confirming) return "Check what I heard above";
      if (state.phase === "thinking") return "Thinking…";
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
            {voiceStatusText(state, Boolean(voice.confirmation))}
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

/**
 * A spoken save or task, shown before anything runs: what was heard, a field to correct it,
 * and the choices. The corrected text is routed again when the user confirms.
 */
function VoiceConfirm({
  confirmation,
  lastAnswer,
  busy,
}: {
  confirmation: VoiceConfirmationView;
  lastAnswer: string | null;
  busy: boolean;
}) {
  const [text, setText] = useState(confirmation.transcript);
  const inputId = useId();
  const trimmed = text.trim();
  const kind = trimmed ? interpretMessage(trimmed, { lastAnswer }, "voice").route.kind : "ask";
  const run = () => {
    if (!trimmed || busy) return;
    if (kind === "ask") confirmation.answerInstead(trimmed);
    else confirmation.confirm(trimmed);
  };
  return (
    <div
      role="group"
      aria-label="Confirm what Devasya heard"
      data-testid="voice-confirm"
      data-route={kind}
      className="animate-rise bg-surface-muted flex flex-col gap-2 rounded-2xl px-4 py-3 text-sm"
    >
      <p className="font-medium" data-testid="voice-confirm-question">
        {VOICE_CONFIRM[kind]}
      </p>
      <p data-testid="voice-confirm-heard" className="text-muted-foreground text-xs">
        Heard: <span className="italic">{confirmation.transcript}</span>
      </p>
      <label htmlFor={inputId} className="sr-only">
        Correct what Devasya heard
      </label>
      <input
        id={inputId}
        data-testid="voice-confirm-input"
        value={text}
        maxLength={MAX_TASK_CHARS}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault();
            run();
          }
        }}
        className="bg-surface focus-visible:border-ring focus-visible:ring-ring/20 h-9 rounded-lg border px-3 text-sm outline-none focus-visible:ring-3 focus-visible:outline-none"
      />
      <div className="flex flex-wrap gap-2">
        {kind !== "ask" ? (
          <Button
            type="button"
            size="sm"
            disabled={!trimmed || busy}
            data-testid="voice-confirm-run"
            onClick={run}
          >
            {kind === "capture" ? "Save as page" : "Start task"}
          </Button>
        ) : null}
        <Button
          type="button"
          size="sm"
          variant={kind === "ask" ? "default" : "outline"}
          disabled={!trimmed || busy}
          data-testid="voice-confirm-answer"
          onClick={() => confirmation.answerInstead(trimmed)}
        >
          Just answer it
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          data-testid="voice-confirm-cancel"
          onClick={confirmation.cancel}
        >
          Cancel
        </Button>
      </div>
    </div>
  );
}
