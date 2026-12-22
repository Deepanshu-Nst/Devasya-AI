"use client";

import { SendHorizontal } from "lucide-react";
import { useId, useRef, useState, type KeyboardEvent } from "react";

import { Button } from "@devasya/ui/components/button";

import { newIdempotencyKey, type CreateRunInput } from "@/lib/api/agents";
import type { Workflow } from "@/lib/api/agents-schemas";

import { routeTask } from "../workflows/route-task";
import { PagePicker, WorkflowPicker } from "../workflows/workflow-picker";
import { workflowOption } from "../workflows/workflows";
import { MAX_TASK_CHARS } from "./messages";

/**
 * Task input. The idempotency key is created per distinct task (text, workflow and page) and
 * reused if the same task is submitted again (for example after a network error), so a
 * double submit can never start two runs.
 */
export function TaskComposer({
  workspaceName,
  pending,
  error,
  onSubmit,
  initialTask = "",
  unavailableReason = null,
}: {
  workspaceName: string;
  pending: boolean;
  error: string | null;
  onSubmit: (task: CreateRunInput) => Promise<boolean>;
  /** Prefill, e.g. from `/delegate?task=…`. Never submitted automatically. */
  initialTask?: string;
  /** Set when the server reports that agents cannot run; submitting is disabled. */
  unavailableReason?: string | null;
}) {
  const [draft, setDraft] = useState(initialTask.slice(0, MAX_TASK_CHARS));
  // null: Devasya chooses the workflow from the task text (routeTask). Experts can pick one
  // under "Advanced"; maintenance always needs that, because it needs a page.
  const [manualWorkflow, setManualWorkflow] = useState<Workflow | null>(null);
  const routed = routeTask(draft);
  const workflow: Workflow = manualWorkflow ?? routed.workflow;
  const [pageId, setPageId] = useState<string | null>(null);
  const option = workflowOption(workflow);
  const keyRef = useRef<{ text: string; key: string } | null>(null);
  const hintId = useId();
  const length = draft.trim().length;
  const tooLong = draft.length > MAX_TASK_CHARS;
  const missingPage = option.needsPage && !pageId;
  const blocked = unavailableReason !== null;
  const canSend = !pending && !blocked && length > 0 && !tooLong && !missingPage;

  async function submit() {
    if (!canSend) return;
    const request = draft.trim();
    const page = option.needsPage ? pageId : null;
    const identity = `${workflow}\u0000${page ?? ""}\u0000${request}`;
    if (keyRef.current?.text !== identity)
      keyRef.current = { text: identity, key: newIdempotencyKey() };
    const ok = await onSubmit({
      request,
      idempotencyKey: keyRef.current.key,
      workflow,
      pageId: page,
    });
    if (ok) {
      keyRef.current = null;
      setDraft("");
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (
      event.key === "Enter" &&
      (event.metaKey || event.ctrlKey) &&
      !event.nativeEvent.isComposing
    ) {
      event.preventDefault();
      void submit();
    }
  }

  return (
    <form
      aria-label="New task"
      className="bg-surface flex flex-col gap-2 rounded-xl border p-3"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <label htmlFor="delegate-task" className="text-sm font-medium">
        What should the agent do in <span data-testid="delegate-workspace">{workspaceName}</span>?
      </label>
      <textarea
        id="delegate-task"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={onKeyDown}
        aria-describedby={hintId}
        aria-invalid={tooLong}
        rows={3}
        placeholder="For example: summarize my meeting notes and propose adding a follow-up list to the Roadmap page"
        className="bg-surface-muted placeholder:text-muted-foreground focus-visible:ring-ring min-h-20 resize-y rounded-md border px-3 py-2 text-sm outline-none focus-visible:ring-2"
      />
      {manualWorkflow === null ? (
        length > 0 ? (
          <p
            className="text-muted-foreground text-xs"
            aria-live="polite"
            data-testid="route-explanation"
          >
            {routed.explanation}
          </p>
        ) : null
      ) : (
        <p className="text-muted-foreground text-xs" data-testid="route-explanation">
          You chose the {option.label} workflow.{" "}
          <button
            type="button"
            className="text-accent underline-offset-2 hover:underline"
            onClick={() => setManualWorkflow(null)}
          >
            Let Devasya choose
          </button>
        </p>
      )}
      <details
        className="text-sm"
        data-testid="delegate-advanced"
        open={manualWorkflow !== null || undefined}
      >
        <summary className="text-muted-foreground w-fit cursor-pointer text-xs select-none">
          Advanced
        </summary>
        <div className="mt-2 flex flex-col gap-2">
          <WorkflowPicker value={workflow} onChange={setManualWorkflow} disabled={pending} />
          {option.needsPage ? <PagePicker value={pageId} onChange={setPageId} required /> : null}
        </div>
      </details>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p
          id={hintId}
          className={`text-xs ${tooLong ? "text-destructive" : "text-muted-foreground"}`}
        >
          {draft.length}/{MAX_TASK_CHARS} · The agent only proposes changes. Nothing is applied
          until you approve it. Ctrl+Enter to send.
          {missingPage ? " Choose the page to process first." : ""}
        </p>
        <Button type="submit" disabled={!canSend} data-testid="delegate-submit">
          <SendHorizontal aria-hidden="true" /> {pending ? "Starting…" : "Start task"}
        </Button>
      </div>
      {blocked ? (
        <p
          role="status"
          className="text-muted-foreground text-sm"
          data-testid="delegate-unavailable"
        >
          {"Agents can't run right now."} {unavailableReason}
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="text-destructive text-sm" data-testid="delegate-error">
          {error}
        </p>
      ) : null}
    </form>
  );
}
