"use client";

import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bot,
  Hand,
  MessageSquareText,
  Mic,
  MicOff,
  Play,
  Radio,
  Square,
  Volume2,
} from "lucide-react";
import { useEffect, useId, useState } from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";
import { cn } from "@devasya/ui/lib/utils";

import { PageHeader } from "@/components/page-header";
import { getVoiceConfig } from "@/lib/api/voice";
import type { VoiceConfig, VoiceMode } from "@/lib/api/voice-schemas";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope } from "../workspace/use-workspace";
import { useWorkspaceState } from "../workspace/workspace-provider";
import { ChangesetCard, DecidedChangeset, RunProgress } from "./delegate-panel";
import { micIndicatorState, MicIndicator } from "./mic-indicator";
import { describeMissing, endReasonText, PROBLEM_TEXT } from "./messages";
import { isSessionOpen } from "./state";
import { TurnItem } from "./turn-view";
import { useTalkSession } from "./use-talk-session";
import { groupVoices } from "./voice-names";

const SENSITIVITY_KEY = "devasya.talk.sensitivity";

function isEditable(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

function ProviderStatus({ config }: { config: VoiceConfig }) {
  if (!config.available) {
    return (
      <div
        role="alert"
        data-testid="voice-unavailable"
        className="flex flex-col gap-1 rounded-lg border border-amber-500/60 bg-amber-500/10 p-4 text-sm"
      >
        <p className="flex items-center gap-2 font-medium">
          <AlertTriangle className="size-4" aria-hidden="true" /> Voice is not available
        </p>
        <ul className="text-muted-foreground list-disc pl-5 text-xs">
          {config.missing.length > 0 ? (
            config.missing.map((entry) => <li key={entry}>{describeMissing(entry)}</li>)
          ) : (
            <li>No speech providers are configured on the server.</li>
          )}
        </ul>
        <p className="text-muted-foreground text-xs">
          Voice sessions cannot start until an administrator configures speech recognition and
          speech synthesis.
        </p>
        <p className="text-muted-foreground text-xs" data-testid="voice-admin-hint">
          Administrators: set <code>VOICE_ASR_PROVIDER</code> and <code>VOICE_TTS_PROVIDER</code> in
          the API configuration, then restart the API.
        </p>
      </div>
    );
  }
  return (
    <details className="text-muted-foreground text-xs" data-testid="voice-details">
      <summary className="w-fit cursor-pointer select-none">Details</summary>
      <p data-testid="voice-providers" className="mt-1">
        Speech recognition: {config.asr?.provider}
        {config.asr?.fake ? " (test double)" : ""}. Speech synthesis: {config.tts?.provider}
        {config.tts?.fake ? " (test double)" : ""}.
      </p>
    </details>
  );
}

export function TalkWorkspace() {
  const workspace = useWorkspaceState();
  if (workspace.status === "loading") {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading workspace" /> Loading…
      </p>
    );
  }
  if (workspace.status === "error") {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">Could not load your workspace.</p>
        <Button variant="outline" size="sm" onClick={workspace.retry}>
          Retry
        </Button>
      </div>
    );
  }
  // Keyed by workspace: switching workspaces unmounts this tree, which ends the session.
  return (
    <TalkSession
      key={workspace.workspace.id}
      workspaceId={workspace.workspace.id}
      workspaceName={workspace.workspace.name}
    />
  );
}

function TalkSession({
  workspaceId,
  workspaceName,
}: {
  workspaceId: string;
  workspaceName: string;
}) {
  const scope = useWorkspaceScope();
  const { controller, state } = useTalkSession(workspaceId);
  const config = useQuery({
    queryKey: queryKeys.voiceConfig(scope?.userId ?? "", workspaceId),
    queryFn: ({ signal }) => getVoiceConfig(workspaceId, signal),
    enabled: scope !== null,
    staleTime: 30_000,
  });
  const [voice, setVoice] = useState<string>("");
  const [sensitivity, setSensitivity] = useState(0.5);
  const voiceId = useId();
  const sensitivityId = useId();
  const open = isSessionOpen(state.status);
  const starting = state.status === "requesting-mic" || state.status === "connecting";
  const live = state.status === "live" || state.status === "reconnecting";
  const voices = config.data?.tts?.voices ?? [];
  const available = config.data?.available === true;

  // Sensitivity is a local preference, not audio: persisting the number is fine.
  useEffect(() => {
    const stored = Number(window.localStorage.getItem(SENSITIVITY_KEY));
    if (
      Number.isFinite(stored) &&
      stored >= 0 &&
      stored <= 1 &&
      window.localStorage.getItem(SENSITIVITY_KEY)
    ) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setSensitivity(stored);
      controller.setSensitivity(stored);
    }
  }, [controller]);

  // Hold Space to talk (push-to-talk). Released on key up, blur, or leaving the page.
  useEffect(() => {
    if (!live || state.inputMode !== "push-to-talk") return;
    const down = (event: KeyboardEvent) => {
      if (event.code !== "Space" || event.repeat || isEditable(event.target)) return;
      event.preventDefault();
      controller.setPushToTalk(true);
    };
    const up = (event: KeyboardEvent) => {
      if (event.code !== "Space") return;
      controller.setPushToTalk(false);
    };
    const blur = () => controller.setPushToTalk(false);
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
      window.removeEventListener("blur", blur);
    };
  }, [controller, live, state.inputMode]);

  const mode = state.mode;
  const problem = state.problem ? PROBLEM_TEXT[state.problem] : null;
  const endNote = endReasonText(state.endedReason);
  const speaking = state.phase === "speaking";
  const lastTurnId = state.turns.at(-1)?.turnId;
  const indicator = micIndicatorState(state);

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4" data-testid="talk-workspace">
      <PageHeader
        title="Talk"
        description="Speak to your workspace. Ask questions and hear cited answers, or delegate a task and approve the changes it proposes."
      >
        <p
          data-testid="talk-workspace-context"
          className="bg-surface-muted rounded-md border px-3 py-1.5 text-xs"
        >
          Workspace: <span className="font-medium">{workspaceName}</span>
        </p>
      </PageHeader>

      {config.isPending && scope ? (
        <p className="text-muted-foreground flex items-center gap-2 text-sm">
          <Spinner label="Checking voice providers" /> Checking voice providers…
        </p>
      ) : config.isError ? (
        <div
          role="alert"
          data-testid="voice-config-error"
          className="flex flex-col items-start gap-2 text-sm"
        >
          <p className="text-destructive">Could not check whether voice is available.</p>
          <Button variant="outline" size="sm" onClick={() => void config.refetch()}>
            Retry
          </Button>
        </div>
      ) : config.data ? (
        <ProviderStatus config={config.data} />
      ) : null}

      <MicIndicator state={state} />

      {problem ? (
        <div
          role="alert"
          data-testid="voice-problem"
          data-problem={state.problem}
          className="border-destructive/50 bg-destructive/10 flex flex-col gap-1 rounded-lg border p-4 text-sm"
        >
          <p className="font-medium">{problem.title}</p>
          <p className="text-muted-foreground text-xs">{problem.detail}</p>
          {endNote ? <p className="text-muted-foreground text-xs">{endNote}</p> : null}
        </div>
      ) : null}

      {state.notices.length > 0 ? (
        <ul className="flex flex-col gap-1" aria-label="Voice notices">
          {state.notices.map((notice) => (
            <li
              key={notice.id}
              data-testid="voice-notice"
              data-tone={notice.tone}
              className={cn(
                "flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs",
                notice.tone === "error" && "border-destructive/50 bg-destructive/10",
                notice.tone === "warning" && "border-amber-500/60 bg-amber-500/10",
              )}
            >
              <span className="flex-1">{notice.text}</span>
              <button
                type="button"
                className="text-muted-foreground underline"
                onClick={() => controller.dismissNotice(notice.id)}
              >
                Dismiss
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      <section
        aria-label="Voice session controls"
        className="flex flex-col gap-4 rounded-lg border p-4"
      >
        <fieldset className="flex flex-col gap-2" disabled={starting}>
          <legend className="text-muted-foreground text-xs font-medium uppercase">Mode</legend>
          <div role="radiogroup" aria-label="Voice mode" className="flex flex-wrap gap-2">
            {(
              [
                ["ask", "Ask", MessageSquareText, "Answers from your workspace, with sources."],
                ["delegate", "Delegate", Bot, "The agent plans and proposes changes."],
              ] as const satisfies readonly (readonly [VoiceMode, string, unknown, string])[]
            ).map(([value, label, Icon, hint]) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={mode === value}
                data-testid={`mode-${value}`}
                onClick={() => controller.setMode(value)}
                className={cn(
                  "flex min-w-40 flex-1 items-start gap-2 rounded-md border p-3 text-left text-sm",
                  mode === value ? "border-accent bg-accent/10" : "hover:bg-muted",
                )}
              >
                <Icon className="mt-0.5 size-4" aria-hidden="true" />
                <span className="flex flex-col">
                  <span className="font-medium">{label}</span>
                  <span className="text-muted-foreground text-xs">{hint}</span>
                </span>
              </button>
            ))}
          </div>
          {mode === "delegate" ? (
            <p
              data-testid="delegate-approval-note"
              className="text-muted-foreground flex items-center gap-2 text-xs"
            >
              Delegate mode never changes your pages on its own. Every change needs your explicit
              approval.
            </p>
          ) : null}
        </fieldset>

        <div className="flex flex-wrap items-end gap-4">
          <div role="radiogroup" aria-label="Input mode" className="flex gap-1">
            {(
              [
                ["hands-free", "Hands-free", Radio],
                ["push-to-talk", "Push to talk", Hand],
              ] as const
            ).map(([value, label, Icon]) => (
              <Button
                key={value}
                type="button"
                role="radio"
                aria-checked={state.inputMode === value}
                variant={state.inputMode === value ? "secondary" : "outline"}
                size="sm"
                data-testid={`input-${value}`}
                onClick={() => controller.setInputMode(value)}
              >
                <Icon aria-hidden="true" /> {label}
              </Button>
            ))}
          </div>
          <div className="flex flex-col gap-1 text-xs">
            <label htmlFor={voiceId} className="text-muted-foreground">
              Voice
            </label>
            <select
              id={voiceId}
              data-testid="voice-select"
              className="bg-surface h-8 rounded-md border px-2 text-sm"
              value={voice}
              disabled={voices.length === 0}
              onChange={(event) => {
                setVoice(event.target.value);
                controller.setVoice(event.target.value || null);
              }}
            >
              <option value="">Default</option>
              {groupVoices(voices).map((group) => (
                <optgroup key={group.language} label={group.language}>
                  {group.voices.map((info) => (
                    <option key={info.id} value={info.id}>
                      {info.label}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          </div>
          <div className="flex flex-col gap-1 text-xs">
            <label htmlFor={sensitivityId} className="text-muted-foreground">
              Voice sensitivity
            </label>
            <input
              id={sensitivityId}
              data-testid="vad-sensitivity"
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={sensitivity}
              onChange={(event) => {
                const value = Number(event.target.value);
                setSensitivity(value);
                controller.setSensitivity(value);
                window.localStorage.setItem(SENSITIVITY_KEY, String(value));
              }}
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {open ? (
            <Button
              type="button"
              variant="outline"
              data-testid="stop-session"
              onClick={() => controller.stop()}
              className="border-red-500/60"
            >
              <Square aria-hidden="true" /> Stop voice session
            </Button>
          ) : (
            <Button
              type="button"
              data-testid="start-session"
              disabled={!available || starting}
              onClick={() => void controller.start({ mode, voice: voice || null })}
            >
              {starting ? <Spinner label="Starting" /> : <Mic aria-hidden="true" />}
              Start voice session
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            data-testid="mute-toggle"
            aria-pressed={state.muted}
            disabled={!live}
            onClick={() => controller.setMuted(!state.muted)}
          >
            {state.muted ? <MicOff aria-hidden="true" /> : <Mic aria-hidden="true" />}
            {state.muted ? "Unmute" : "Mute"}
          </Button>
          <Button
            type="button"
            variant="outline"
            data-testid="interrupt"
            disabled={!live || (state.phase === "listening" && state.currentTurnId === null)}
            onClick={() => controller.interrupt()}
          >
            <Square aria-hidden="true" /> {speaking ? "Stop speaking" : "Interrupt"}
          </Button>
          <Button
            type="button"
            variant="outline"
            data-testid="replay"
            disabled={!live || !state.replayAvailable}
            onClick={() => controller.replay()}
          >
            <Play aria-hidden="true" /> Replay last response
          </Button>
          {live && state.inputMode === "push-to-talk" ? (
            <Button
              type="button"
              data-testid="ptt-button"
              variant={state.pttHeld ? "accent" : "secondary"}
              disabled={state.muted}
              onPointerDown={(event) => {
                event.currentTarget.setPointerCapture(event.pointerId);
                controller.setPushToTalk(true);
              }}
              onPointerUp={() => controller.setPushToTalk(false)}
              onPointerCancel={() => controller.setPushToTalk(false)}
              onKeyDown={(event) => {
                if (event.code === "Space" || event.code === "Enter") {
                  event.preventDefault();
                  if (!event.repeat) controller.setPushToTalk(true);
                }
              }}
              onKeyUp={(event) => {
                if (event.code === "Space" || event.code === "Enter")
                  controller.setPushToTalk(false);
              }}
            >
              <Hand aria-hidden="true" />{" "}
              {state.pttHeld ? "Release to send" : "Hold to talk (Space)"}
            </Button>
          ) : null}
          {state.status === "reconnecting" ? (
            <span
              role="status"
              data-testid="reconnecting"
              className="text-muted-foreground flex items-center gap-2 text-xs"
            >
              <Spinner label="Reconnecting" /> Connection lost. Reconnecting…
            </span>
          ) : null}
        </div>
        <p
          className="text-muted-foreground text-xs"
          data-testid="session-status"
          data-status={state.status}
          data-indicator={indicator}
        >
          {state.status === "live"
            ? "Voice session is live."
            : state.status === "idle"
              ? "No voice session. The microphone is only used after you start one."
              : state.status === "requesting-mic"
                ? "Waiting for microphone permission…"
                : state.status === "connecting"
                  ? "Connecting…"
                  : state.status === "reconnecting"
                    ? "Reconnecting…"
                    : "Stopping…"}
        </p>
      </section>

      {live && (state.partial || state.localSpeaking) ? (
        <p
          data-testid="partial-transcript"
          aria-live="polite"
          className="text-muted-foreground bg-surface-muted min-h-9 rounded-md border border-dashed px-3 py-2 text-sm italic"
        >
          {state.partial || "Listening…"}
        </p>
      ) : null}

      {state.draft ? (
        <form
          aria-label="Review what you said"
          data-testid="transcript-draft"
          className="flex flex-col gap-2 rounded-lg border p-3"
          onSubmit={(event) => {
            event.preventDefault();
            const draft = state.draft;
            if (draft) controller.submitUtterance(draft.utteranceId, draft.text);
          }}
        >
          <label htmlFor="draft-text" className="text-xs font-medium">
            Check what you said. Edit it if needed, then send.
          </label>
          <textarea
            id="draft-text"
            data-testid="draft-text"
            value={state.draft.text}
            rows={2}
            onChange={(event) => controller.editDraft(event.target.value)}
            className="bg-surface rounded-md border p-2 text-sm"
          />
          <div className="flex gap-2">
            <Button type="submit" size="sm" data-testid="draft-send">
              Send
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => controller.discardDraft()}
            >
              Discard
            </Button>
          </div>
        </form>
      ) : null}

      {state.turns.length > 0 ? (
        <section aria-label="Conversation" className="flex flex-col gap-4">
          <h2 className="text-muted-foreground text-xs font-medium tracking-wide uppercase">
            Conversation
          </h2>
          <ol data-testid="voice-transcript" className="flex flex-col gap-6">
            {state.turns.map((turn) => (
              <TurnItem
                key={turn.turnId}
                turn={turn}
                speaking={speaking && turn.turnId === lastTurnId}
              />
            ))}
          </ol>
        </section>
      ) : live ? (
        <p className="text-muted-foreground flex items-center gap-2 text-sm">
          <Volume2 className="size-4" aria-hidden="true" />
          {state.inputMode === "hands-free"
            ? "Speak when you are ready."
            : "Hold Space or the talk button and speak."}
        </p>
      ) : null}

      {state.runs.map((run) => (
        <RunProgress key={run.runId} run={run} />
      ))}
      {state.pending ? (
        <ChangesetCard
          pending={state.pending}
          onApprove={() => controller.decide("approve")}
          onReject={() => controller.decide("reject")}
        />
      ) : null}
      {state.decided.map((decided) => (
        <DecidedChangeset key={decided.changesetId} decided={decided} />
      ))}
      {state.runs.length > 0 && live ? (
        <div>
          <Button variant="ghost" size="sm" onClick={() => controller.cancelRun()}>
            Cancel the delegated task
          </Button>
        </div>
      ) : null}
    </div>
  );
}
