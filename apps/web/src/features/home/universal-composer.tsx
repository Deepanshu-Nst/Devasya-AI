"use client";

import { Mic, Paperclip, SendHorizontal } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useRef, useState, type ChangeEvent, type KeyboardEvent } from "react";

import { Button } from "@devasya/ui/components/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@devasya/ui/components/tooltip";
import { cn } from "@devasya/ui/lib/utils";

import { newIdempotencyKey } from "@/lib/api/agents";
import type { CaptureInput, CaptureResult } from "@/lib/api/captures";
import { MAX_CAPTURE_CHARS } from "@/lib/api/captures";

import { delegateErrorMessage, MAX_TASK_CHARS } from "../delegate/messages";
import { useCreateRun } from "../delegate/use-delegate";
import {
  CAPTURE_FILE_ACCEPT,
  captureErrorMessage,
  formatForText,
  readCaptureFile,
} from "../inbox/capture";
import { useCapture } from "../inbox/use-capture";
import { routeTask } from "../workflows/route-task";
import { useCapabilities } from "../workspace/use-capabilities";
import { canEditRole, useWorkspaceScope } from "../workspace/use-workspace";
import { INTENT_DESCRIPTIONS, INTENT_LABELS, inferIntent, type ComposerIntent } from "./intent";

const ALL_INTENTS: readonly ComposerIntent[] = ["ask", "capture", "delegate"];
const VIEWER_REASON = "You have view-only access to this workspace.";

const SUBMIT_LABELS: Record<ComposerIntent, string> = {
  ask: "Get answer",
  capture: "Save capture",
  delegate: "Start task",
};

interface Availability {
  available: boolean;
  reason: string | null;
}

export interface UniversalComposerProps {
  /** Intents offered; a single intent hides the selector (e.g. capture-only). */
  intents?: readonly ComposerIntent[];
  label?: string;
  placeholder?: string;
  className?: string;
}

/**
 * One input for asking, capturing and delegating. The intent is inferred from the wording
 * until the user picks one; their choice always wins. Actions whose capability the server
 * reports as unavailable are disabled with the server's reason.
 */
export function UniversalComposer({
  intents = ALL_INTENTS,
  label = "What's on your mind?",
  placeholder = "Ask a question, jot down a note, or describe a task…",
  className,
}: UniversalComposerProps) {
  const router = useRouter();
  const scope = useWorkspaceScope();
  const capabilities = useCapabilities();
  const capture = useCapture();
  const createRun = useCreateRun();

  const [text, setText] = useState("");
  const [explicit, setExplicit] = useState<ComposerIntent | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [captured, setCaptured] = useState<CaptureResult | null>(null);
  const runKeyRef = useRef<{ text: string; key: string } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const textareaId = useId();
  const hintId = useId();
  const reasonId = useId();

  const canEdit = scope !== null && canEditRole(scope.role);
  const caps = capabilities.data;

  function availability(intent: ComposerIntent): Availability {
    if (intent !== "ask" && scope && !canEdit) return { available: false, reason: VIEWER_REASON };
    // Until the server answers, actions stay enabled; the server still rejects what it can't do.
    const cap = caps?.[intent];
    if (!cap || cap.available) return { available: true, reason: null };
    return {
      available: false,
      reason: cap.reason ?? `${INTENT_LABELS[intent]} isn't available right now.`,
    };
  }

  const single = intents.length === 1 ? intents[0]! : null;
  const inferred = inferIntent(text);
  const inferredOffered = intents.includes(inferred) ? inferred : (intents[0] ?? "capture");
  const intent: ComposerIntent = single ?? explicit ?? inferredOffered;
  const current = availability(intent);
  const trimmed = text.trim();
  const pending = capture.isPending || createRun.isPending;
  const tooLong =
    (intent === "delegate" && text.length > MAX_TASK_CHARS) ||
    (intent === "capture" && text.length > MAX_CAPTURE_CHARS);
  // No workspace yet (still loading): nothing can be submitted, so nothing fails silently.
  const canSubmit =
    scope !== null && trimmed.length > 0 && current.available && !pending && !tooLong;
  const route = intent === "delegate" && trimmed ? routeTask(trimmed) : null;
  const captureAvailable = intents.includes("capture") ? availability("capture") : null;

  function runCapture(input: CaptureInput, clearText: boolean) {
    setError(null);
    setCaptured(null);
    capture.mutate(input, {
      onSuccess: (result) => {
        setCaptured(result);
        if (clearText) {
          setText("");
          setExplicit(null);
        }
      },
      onError: (cause) => setError(captureErrorMessage(cause)),
    });
  }

  function submit() {
    if (!canSubmit) return;
    setError(null);
    if (intent === "ask") {
      router.push(`/ask?q=${encodeURIComponent(trimmed)}`);
      return;
    }
    if (intent === "capture") {
      runCapture({ content: text, format: formatForText(text), source: "note" }, true);
      return;
    }
    const decision = routeTask(trimmed);
    const identity = `${decision.workflow}\u0000${trimmed}`;
    if (runKeyRef.current?.text !== identity) {
      runKeyRef.current = { text: identity, key: newIdempotencyKey() };
    }
    setCaptured(null);
    createRun.mutate(
      { request: trimmed, idempotencyKey: runKeyRef.current.key, workflow: decision.workflow },
      {
        onSuccess: (run) => {
          runKeyRef.current = null;
          router.push(`/delegate/runs/${run.id}`);
        },
        onError: (cause) => setError(delegateErrorMessage(cause)),
      },
    );
  }

  async function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError(null);
    setCaptured(null);
    try {
      const read = await readCaptureFile(file);
      runCapture(
        {
          content: read.content,
          title: read.title,
          format: read.format,
          source: "file",
          file_name: read.fileName,
        },
        false,
      );
    } catch (cause) {
      setError(captureErrorMessage(cause));
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (
      event.key === "Enter" &&
      (event.metaKey || event.ctrlKey) &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      submit();
    }
  }

  const voice = caps?.voice;

  return (
    <form
      aria-label="Composer"
      data-testid="universal-composer"
      className={cn("bg-surface flex flex-col gap-3 rounded-xl border p-4 shadow-xs", className)}
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <label htmlFor={textareaId} className="text-sm font-medium">
        {label}
      </label>
      <textarea
        id={textareaId}
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          if (captured) setCaptured(null);
        }}
        onKeyDown={onKeyDown}
        rows={3}
        aria-describedby={`${hintId}${current.available ? "" : ` ${reasonId}`}`}
        aria-invalid={tooLong}
        placeholder={placeholder}
        className="bg-surface-muted placeholder:text-muted-foreground focus-visible:ring-ring min-h-24 resize-y rounded-md border px-3 py-2 text-sm outline-none focus-visible:ring-2"
      />

      {single ? null : (
        <div className="flex flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label="What should Devasya do?"
            className="bg-muted inline-flex rounded-lg p-0.5"
          >
            {intents.map((option) => {
              const state = availability(option);
              const selected = option === intent;
              return (
                <button
                  key={option}
                  type="button"
                  aria-pressed={selected}
                  disabled={!state.available}
                  title={state.reason ?? INTENT_DESCRIPTIONS[option]}
                  onClick={() => setExplicit(option)}
                  className={cn(
                    "focus-visible:ring-ring rounded-md px-3 py-1 text-sm font-medium transition-colors outline-none focus-visible:ring-2 disabled:cursor-not-allowed disabled:opacity-50",
                    selected
                      ? "bg-surface text-foreground shadow-xs"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {INTENT_LABELS[option]}
                </button>
              );
            })}
          </div>
          <p className="text-muted-foreground text-xs" data-testid="composer-intent">
            {explicit ? (
              <>
                You chose {INTENT_LABELS[intent]}.{" "}
                <button
                  type="button"
                  onClick={() => setExplicit(null)}
                  className="text-accent underline-offset-4 hover:underline"
                >
                  Choose automatically
                </button>
              </>
            ) : trimmed ? (
              <>
                Looks like {INTENT_LABELS[intent]}: {INTENT_DESCRIPTIONS[intent]}
              </>
            ) : (
              "Devasya picks Ask, Capture or Delegate from what you type. You can change it."
            )}
          </p>
        </div>
      )}

      {route ? (
        <p className="text-muted-foreground text-sm" data-testid="composer-route">
          {route.explanation}
        </p>
      ) : null}

      {current.available ? null : (
        <p id={reasonId} className="text-muted-foreground text-sm" data-testid="composer-reason">
          {INTENT_LABELS[intent]} is unavailable: {current.reason}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1">
          {captureAvailable ? (
            <>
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
                size="sm"
                disabled={!captureAvailable.available || pending}
                title={captureAvailable.reason ?? "Import a text or Markdown file (up to 1 MB)"}
                onClick={() => fileRef.current?.click()}
              >
                <Paperclip aria-hidden="true" />
                Attach
              </Button>
              <span className="text-muted-foreground hidden text-xs sm:inline">
                Text and Markdown files
              </span>
            </>
          ) : null}
          {single ? null : (
            <VoiceButton
              available={voice?.available ?? false}
              reason={voiceReason(voice, capabilities.isPending)}
            />
          )}
        </div>
        <div className="flex items-center gap-2">
          <span id={hintId} className="text-muted-foreground hidden text-xs sm:inline">
            {tooLong
              ? intent === "delegate"
                ? `Tasks can be up to ${MAX_TASK_CHARS.toLocaleString("en-US")} characters.`
                : `Captures can be up to ${MAX_CAPTURE_CHARS.toLocaleString("en-US")} characters.`
              : "Ctrl+Enter to send"}
          </span>
          <Button type="submit" disabled={!canSubmit} data-testid="composer-submit">
            <SendHorizontal aria-hidden="true" />
            {pending ? "Working…" : SUBMIT_LABELS[intent]}
          </Button>
        </div>
      </div>

      {error ? (
        <p role="alert" className="text-destructive text-sm" data-testid="composer-error">
          {error}
        </p>
      ) : null}
      {captured ? (
        <p role="status" className="text-sm" data-testid="composer-captured">
          Saved as a new page: <span className="font-medium">{captured.title || "Untitled"}</span>.{" "}
          <Link
            href={`/pages/${captured.page_id}`}
            className="text-accent font-medium underline-offset-4 hover:underline"
          >
            Open page
          </Link>
        </p>
      ) : null}
    </form>
  );
}

function voiceReason(
  voice: { available: boolean; reason: string | null } | undefined,
  loading: boolean,
): string {
  if (voice?.available) return "Talk to your workspace";
  if (!voice)
    return loading ? "Checking whether voice is available…" : "Voice isn't available right now.";
  return voice.reason ?? "Voice isn't available right now.";
}

function VoiceButton({ available, reason }: { available: boolean; reason: string }) {
  if (available) {
    return (
      <Button asChild variant="ghost" size="icon" aria-label="Talk to your workspace">
        <Link href="/talk">
          <Mic aria-hidden="true" />
        </Link>
      </Button>
    );
  }
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        {/* A disabled button gets no pointer events, so the wrapper carries the tooltip. */}
        <span
          role="button"
          tabIndex={0}
          aria-disabled="true"
          aria-label={`Voice unavailable: ${reason}`}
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
      <TooltipContent>{reason}</TooltipContent>
    </Tooltip>
  );
}
