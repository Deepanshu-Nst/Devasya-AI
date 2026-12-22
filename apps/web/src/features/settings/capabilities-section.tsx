"use client";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import type { CapabilityName } from "@/lib/api/capabilities";

import { useCapabilities } from "../workspace/use-capabilities";

export const CAPABILITY_LABELS: Record<CapabilityName, { label: string; description: string }> = {
  ask: { label: "Ask", description: "Cited answers from your pages" },
  delegate: { label: "Delegate", description: "Agents that propose edits for review" },
  capture: { label: "Capture", description: "Quick notes and file imports" },
  voice: { label: "Voice", description: "Talk to your workspace" },
  semantic_search: { label: "Semantic search", description: "Search by meaning, not only words" },
  mcp_server: { label: "MCP server", description: "Access from other tools over MCP" },
};

const ORDER: readonly CapabilityName[] = [
  "ask",
  "delegate",
  "capture",
  "voice",
  "semantic_search",
  "mcp_server",
];

/** What this server can do right now, with the server's reason for anything unavailable. */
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
        <p className="text-destructive">Could not check what this server can do.</p>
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
            <span className="flex flex-col gap-0.5">
              <span className="font-medium">{meta.label}</span>
              <span className="text-muted-foreground text-xs">
                {cap.available ? meta.description : (cap.reason ?? "Not available on this server.")}
              </span>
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
