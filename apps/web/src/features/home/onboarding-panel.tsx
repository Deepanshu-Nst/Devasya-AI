"use client";

import { Bot, FilePlus, FlaskConical, Inbox, MessageSquareText, Mic, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { Button } from "@devasya/ui/components/button";

import { useCreatePage } from "../pages/use-pages";
import { sampleErrorMessage, useOpenSampleWorkspace } from "../workspace/sample-workspace";

export const ASSISTANT_MODES = [
  {
    id: "talk",
    title: "Talk",
    body: "Speak to your workspace and hear answers drawn from your pages.",
    icon: Mic,
  },
  {
    id: "ask",
    title: "Ask",
    body: "Type a question and get an answer with links to the passages it used.",
    icon: MessageSquareText,
  },
  {
    id: "delegate",
    title: "Delegate",
    body: "Describe a task. An agent proposes the edits and you approve each one.",
    icon: Bot,
  },
] as const;

/** First-run guidance for a workspace without pages. */
export function OnboardingPanel({
  canEdit,
  onDismiss,
}: {
  canEdit: boolean;
  onDismiss: () => void;
}) {
  const router = useRouter();
  const createPage = useCreatePage();
  const sample = useOpenSampleWorkspace();

  return (
    <section
      aria-labelledby="onboarding-heading"
      data-testid="onboarding"
      className="bg-surface relative flex flex-col gap-5 rounded-xl border p-5"
    >
      <Button
        variant="ghost"
        size="icon"
        className="absolute top-2 right-2"
        aria-label="Dismiss getting started"
        onClick={onDismiss}
      >
        <X aria-hidden="true" />
      </Button>
      <div className="flex flex-col gap-1 pr-10">
        <h2 id="onboarding-heading" className="text-lg font-semibold tracking-tight">
          Get started
        </h2>
        <p className="text-muted-foreground text-sm">
          Devasya works from your pages. Add a few, then talk to them, ask about them or hand off
          tasks.
        </p>
      </div>
      <ul className="grid gap-3 sm:grid-cols-3">
        {ASSISTANT_MODES.map((mode) => (
          <li
            key={mode.id}
            className="bg-surface-muted flex flex-col gap-1.5 rounded-lg border p-4"
          >
            <mode.icon className="text-accent size-4" aria-hidden="true" />
            <span className="font-medium">{mode.title}</span>
            <span className="text-muted-foreground text-sm">{mode.body}</span>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-2">
        {canEdit ? (
          <>
            <Button asChild variant="outline">
              <Link href="/inbox">
                <Inbox aria-hidden="true" />
                Capture a note
              </Link>
            </Button>
            <Button
              variant="outline"
              disabled={createPage.isPending}
              onClick={() =>
                createPage.mutate(
                  { parentId: null },
                  { onSuccess: (page) => router.push(`/pages/${page.id}`) },
                )
              }
            >
              <FilePlus aria-hidden="true" />
              {createPage.isPending ? "Creating…" : "Create a page"}
            </Button>
          </>
        ) : null}
        <Button disabled={sample.isPending} onClick={() => sample.mutate()}>
          <FlaskConical aria-hidden="true" />
          {sample.isPending ? "Preparing sample…" : "Explore the sample workspace"}
        </Button>
      </div>
      {createPage.isError ? (
        <p role="alert" className="text-destructive text-sm">
          Could not create the page.
        </p>
      ) : null}
      {sample.isError ? (
        <p role="alert" className="text-destructive text-sm">
          {sampleErrorMessage(sample.error)}
        </p>
      ) : null}
    </section>
  );
}
