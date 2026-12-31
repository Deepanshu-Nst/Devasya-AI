"use client";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import type { CapabilityName } from "@/lib/api/capabilities";

import { useCapabilities } from "../workspace/use-capabilities";

export const CAPABILITY_LABELS: Record<CapabilityName, { label: string; description: string }> = {
  ask: { label: "Answers", description: "Answers to your questions, with sources from your pages" },
  delegate: {
    label: "Tasks",
    description: "Devasya proposes changes to your pages for you to review",
  },
  capture: { label: "Saving", description: "Save notes and files as pages" },
  voice: { label: "Voice", description: "Talk to Devasya out loud" },
  semantic_search: {
    label: "Search by meaning",
    description: "Find pages by meaning, not only exact words",
  },
  mcp_server: {
    label: "Access from other apps",
    description: "Other apps and AI tools can use your workspace",
  },
};

const ORDER: readonly CapabilityName[] = [
  "ask",
  "delegate",
  "capture",
  "voice",
  "semantic_search",
  "mcp_server",
];

/** What this server can do right now: a plain reason for anything unavailable, plus the server's setup hint for administrators. */
export function CapabilitiesList() {
  const capabilities = useCapabilities();
  if (capabilities.isPending) {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Checking capabilities" /> Checking…
      </p>
    );
  }
  if (capabilities.isError) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">Couldn&apos;t check what this server can do. Try again.</p>
        <Button variant="outline" size="sm" onClick={() => void capabilities.refetch()}>
          Retry
        </Button>
      </div>
    );
  }
  return (
    <ul aria-label="Capabilities" className="flex flex-col divide-y text-sm">
      {ORDER.map((name) => {
        const cap = capabilities.data[name];
        const meta = CAPABILITY_LABELS[name];
        return (
          <li
            key={name}
            className="flex items-start justify-between gap-3 py-2"
            data-testid={`capability-${name}`}
          >
            <span className="flex min-w-0 flex-col gap-0.5">
              <span className="font-medium">{meta.label}</span>
              <span className="text-muted-foreground text-xs">
                {cap.available ? meta.description : (cap.reason ?? "Not available on this server.")}
              </span>
              {!cap.available && cap.setup ? (
                <code
                  data-testid={`capability-setup-${name}`}
                  className="bg-muted text-foreground mt-1 w-fit rounded px-1.5 py-0.5 font-mono text-[11px] break-all"
                >
                  {cap.setup}
                </code>
              ) : null}
            </span>
            <Badge variant={cap.available ? "success" : "outline"}>
              {cap.available ? "Available" : "Unavailable"}
            </Badge>
          </li>
        );
      })}
    </ul>
  );
}
