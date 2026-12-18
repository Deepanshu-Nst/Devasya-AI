import { Inbox } from "lucide-react";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";

import { PageHeader } from "@/components/page-header";

import { CAPTURE_CHANNELS } from "./capture-channels";

const STEPS = [
  { title: "Capture", body: "Send in voice notes, text, documents or web links." },
  { title: "AI proposes", body: "Devasya suggests where each item should be filed and why." },
  { title: "You approve", body: "Nothing is filed until you accept, edit or reject the proposal." },
] as const;

export function InboxView() {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-8">
      <PageHeader
        title="Inbox"
        description="Everything you capture lands here first, before it is filed."
      />
      <EmptyState
        icon={Inbox}
        title="Your inbox is empty"
        description="Captured voice, text, documents and web clips will arrive here. AI will propose where each item belongs, and you approve every filing."
        plannedFor="M4"
        actions={
          <>
            {CAPTURE_CHANNELS.map((channel) => (
              <Button key={channel.id} variant="outline" size="sm" disabled>
                <channel.icon aria-hidden="true" />
                {channel.label}
                <Badge variant="outline">Coming in {channel.milestone}</Badge>
              </Button>
            ))}
          </>
        }
      >
        <p className="text-muted-foreground text-xs">
          Capture actions are disabled until they are built. Voice capture follows text, documents
          and web.
        </p>
      </EmptyState>
      <section aria-labelledby="how-it-works" className="flex flex-col gap-3">
        <h2 id="how-it-works" className="text-sm font-medium">
          How the inbox will work
        </h2>
        <ol className="grid gap-3 sm:grid-cols-3">
          {STEPS.map((step, index) => (
            <li key={step.title} className="bg-surface flex flex-col gap-1 rounded-lg border p-4">
              <span className="text-accent text-xs font-medium">Step {index + 1}</span>
              <span className="font-medium">{step.title}</span>
              <span className="text-muted-foreground text-sm">{step.body}</span>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
