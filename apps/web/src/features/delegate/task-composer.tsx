"use client";

import { SendHorizontal } from "lucide-react";
import { useId, useRef, useState, type KeyboardEvent } from "react";

import { Button } from "@devasya/ui/components/button";

import { newIdempotencyKey, type CreateRunInput } from "@/lib/api/agents";
import type { Workflow } from "@/lib/api/agents-schemas";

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
}: {
  workspaceName: string;
  pending: boolean;
  error: string | null;
  onSubmit: (task: CreateRunInput) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState("");
  const [workflow, setWorkflow] = useState<Workflow>("delegate");
  const [pageId, setPageId] = useState<string | null>(null);
  const option = workflowOption(workflow);
  const keyRef = useRef<{ text: string; key: string } | null>(null);
  const hintId = useId();
  const length = draft.trim().length;
  const tooLong = draft.length > MAX_TASK_CHARS;
  const missingPage = option.needsPage && !pageId;
  const canSend = !pending && length > 0 && !tooLong && !missingPage;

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
      <WorkflowPicker value={workflow} onChange={setWorkflow} disabled={pending} />
      {option.needsPage ? <PagePicker value={pageId} onChange={setPageId} required /> : null}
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
          <SendHorizontal aria-hidden="true" />{" "}
          {pending ? "Starting…" : workflow === "delegate" ? "Delegate" : `Start ${option.label}`}
        </Button>
      </div>
      {error ? (
        <p role="alert" className="text-destructive text-sm" data-testid="delegate-error">
          {error}
        </p>
      ) : null}
    </form>
  );
}
