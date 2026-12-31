"use client";

import { Code2, FileText, PanelRight } from "lucide-react";
import { useMemo } from "react";

import { cn } from "@devasya/ui/lib/utils";

import { detectArtifacts } from "./artifacts";
import { useChatSurface } from "./chat-context";

/** "Open in canvas" for each long code block or long structured document in an answer. */
export function ArtifactChips({ messageId, content }: { messageId: string; content: string }) {
  const chat = useChatSurface();
  const artifacts = useMemo(() => detectArtifacts(messageId, content), [messageId, content]);
  if (!chat || artifacts.length === 0) return null;
  return (
    <div data-testid="artifact-chips" className="flex flex-wrap gap-2 font-sans">
      {artifacts.map((artifact) => {
        const Icon = artifact.kind === "code" ? Code2 : FileText;
        const open = chat.openArtifactId === artifact.id;
        return (
          <button
            key={artifact.id}
            type="button"
            data-testid="artifact-open"
            data-artifact-id={artifact.id}
            data-artifact-kind={artifact.kind}
            aria-label={`Open in canvas: ${artifact.title}`}
            aria-pressed={open}
            onClick={() => chat.openArtifact(artifact)}
            className={cn(
              "bg-surface hover:border-border-strong focus-visible:ring-ring group flex max-w-full items-center gap-3 rounded-xl border py-2 pr-3 pl-2 text-left text-sm shadow-xs transition-colors outline-none focus-visible:ring-2",
              open && "border-border-strong",
            )}
          >
            <span className="bg-muted text-muted-foreground flex size-8 shrink-0 items-center justify-center rounded-lg">
              <Icon className="size-4" aria-hidden="true" />
            </span>
            <span className="flex min-w-0 flex-col">
              <span className="truncate font-medium">{artifact.title}</span>
              <span className="text-muted-foreground flex items-center gap-1 text-xs">
                <PanelRight className="size-3" aria-hidden="true" /> Open in canvas
              </span>
            </span>
          </button>
        );
      })}
    </div>
  );
}
