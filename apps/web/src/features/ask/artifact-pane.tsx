"use client";

import { Check, Copy, Download, MessageSquareQuote, X } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";

import { Button } from "@devasya/ui/components/button";
import { cn } from "@devasya/ui/lib/utils";

import {
  createHistory,
  currentVersion,
  downloadName,
  saveVersion,
  selectVersion,
  type Artifact,
  type ArtifactHistory,
} from "./artifacts";
import { MarkdownView } from "./markdown-view";

const NO_CITATIONS = new Map();
const COPIED_MS = 1600;

export interface ArtifactStore {
  open: Artifact | null;
  history: ArtifactHistory | null;
  openArtifact: (artifact: Artifact) => void;
  close: () => void;
  save: (content: string) => ArtifactHistory | null;
  select: (index: number) => void;
}

/**
 * The canvas state for this session: which artifact is open and the versions of every
 * artifact opened so far (v1 is the original from the answer; v2+ are saved edits).
 */
export function useArtifactStore(): ArtifactStore {
  const [openId, setOpenId] = useState<string | null>(null);
  const [artifacts, setArtifacts] = useState<Readonly<Record<string, Artifact>>>({});
  const [histories, setHistories] = useState<Readonly<Record<string, ArtifactHistory>>>({});

  const openArtifact = useCallback((artifact: Artifact) => {
    setArtifacts((current) =>
      current[artifact.id] ? current : { ...current, [artifact.id]: artifact },
    );
    setHistories((current) =>
      current[artifact.id]
        ? current
        : { ...current, [artifact.id]: createHistory(artifact.content) },
    );
    setOpenId(artifact.id);
  }, []);
  const close = useCallback(() => setOpenId(null), []);

  const open = openId ? (artifacts[openId] ?? null) : null;
  const history = openId ? (histories[openId] ?? null) : null;

  const save = useCallback(
    (content: string) => {
      if (!openId || !history) return null;
      const next = saveVersion(history, content);
      setHistories((current) => ({ ...current, [openId]: next }));
      return next;
    },
    [openId, history],
  );
  const select = useCallback(
    (index: number) => {
      if (!openId) return;
      setHistories((current) => {
        const existing = current[openId];
        return existing ? { ...current, [openId]: selectVersion(existing, index) } : current;
      });
    },
    [openId],
  );

  return { open, history, openArtifact, close, save, select };
}

function download(artifact: Artifact, content: string) {
  if (typeof URL.createObjectURL !== "function") return;
  const type = artifact.extension === "md" ? "text/markdown" : "text/plain";
  const url = URL.createObjectURL(new Blob([content], { type: `${type};charset=utf-8` }));
  const link = document.createElement("a");
  link.href = url;
  link.download = downloadName(artifact);
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

/**
 * The canvas beside the chat (full screen on small screens): the artifact with Copy,
 * Download, an editor (Preview/Edit for documents), versions and "Ask about my edits".
 */
export function ArtifactPane({
  artifact,
  history,
  onSave,
  onSelect,
  onClose,
  onAskAboutEdits,
}: {
  artifact: Artifact;
  history: ArtifactHistory;
  /** Saves the text as the next version and returns the new history. */
  onSave: (content: string) => ArtifactHistory | null;
  onSelect: (index: number) => void;
  onClose: () => void;
  /** Puts a reference to this version in the composer. */
  onAskAboutEdits: (artifact: Artifact, history: ArtifactHistory) => void;
}) {
  const version = currentVersion(history);
  const [draft, setDraft] = useState(version.content);
  const [view, setView] = useState<"preview" | "edit">(
    artifact.kind === "document" ? "preview" : "edit",
  );
  const [copied, setCopied] = useState(false);
  const closeRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const versionId = useId();

  // A different version or artifact on screen: show its text.
  const shownKey = `${artifact.id}:${history.current}`;
  const [lastKey, setLastKey] = useState(shownKey);
  if (lastKey !== shownKey) {
    setLastKey(shownKey);
    setDraft(version.content);
  }
  const [lastArtifact, setLastArtifact] = useState(artifact.id);
  if (lastArtifact !== artifact.id) {
    setLastArtifact(artifact.id);
    setView(artifact.kind === "document" ? "preview" : "edit");
  }

  useEffect(() => {
    closeRef.current?.focus({ preventScroll: true });
  }, [artifact.id]);

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), COPIED_MS);
    return () => window.clearTimeout(timer);
  }, [copied]);

  const dirty = draft !== version.content;
  const latest = history.versions[history.versions.length - 1]!;
  const edited = history.versions.length > 1 || dirty;
  const isDocument = artifact.kind === "document";

  function save(): ArtifactHistory | null {
    return dirty ? onSave(draft) : history;
  }

  function askAboutEdits() {
    const next = save();
    if (next) onAskAboutEdits(artifact, next);
  }

  return (
    <aside
      role="complementary"
      aria-labelledby={titleId}
      data-testid="artifact-pane"
      data-artifact-id={artifact.id}
      onKeyDown={(event) => {
        if (event.key === "Escape" && !event.defaultPrevented) {
          event.preventDefault();
          onClose();
        }
      }}
      className="bg-surface animate-in fade-in-0 slide-in-from-right-8 fixed inset-0 z-50 flex min-h-0 flex-col duration-300 md:static md:inset-auto md:z-auto md:w-[min(46rem,50%)] md:shrink-0 md:border-l"
    >
      <header className="flex flex-wrap items-center gap-2 border-b px-4 py-2.5">
        <div className="flex min-w-0 flex-1 flex-col">
          <h2 id={titleId} className="truncate text-sm font-semibold" data-testid="artifact-title">
            {artifact.title}
          </h2>
          <p className="text-muted-foreground text-xs">
            {isDocument ? "Document" : artifact.language || "Code"} · {downloadName(artifact)}
          </p>
        </div>
        <label htmlFor={versionId} className="sr-only">
          Version
        </label>
        <select
          id={versionId}
          data-testid="artifact-version"
          value={history.current}
          onChange={(event) => onSelect(Number(event.target.value))}
          className="bg-surface hover:bg-muted focus-visible:ring-ring h-8 rounded-lg border px-2 text-xs font-medium outline-none focus-visible:ring-2"
        >
          {history.versions.map((v, index) => (
            <option key={v.number} value={index}>
              v{v.number}
              {v.number === 1 ? " · original" : " · edited"}
              {v.number === latest.number && history.versions.length > 1 ? " (latest)" : ""}
            </option>
          ))}
        </select>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label={copied ? "Copied" : "Copy artifact"}
          title={copied ? "Copied" : "Copy"}
          data-testid="artifact-copy"
          onClick={() => {
            navigator.clipboard.writeText(draft).then(
              () => setCopied(true),
              () => undefined,
            );
          }}
        >
          {copied ? (
            <Check className="text-success" aria-hidden="true" />
          ) : (
            <Copy aria-hidden="true" />
          )}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label={`Download ${downloadName(artifact)}`}
          title={`Download .${artifact.extension}`}
          data-testid="artifact-download"
          onClick={() => download(artifact, draft)}
        >
          <Download aria-hidden="true" />
        </Button>
        <Button
          ref={closeRef}
          type="button"
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label="Close canvas"
          data-testid="artifact-close"
          onClick={onClose}
        >
          <X aria-hidden="true" />
        </Button>
      </header>

      <div className="flex items-center justify-between gap-2 border-b px-4 py-2">
        {isDocument ? (
          <div role="group" aria-label="View" className="bg-muted flex rounded-lg p-0.5 text-xs">
            {(["preview", "edit"] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                aria-pressed={view === mode}
                data-testid={`artifact-${mode}`}
                onClick={() => setView(mode)}
                className={cn(
                  "focus-visible:ring-ring rounded-md px-2.5 py-1 font-medium outline-none focus-visible:ring-2",
                  view === mode
                    ? "bg-surface text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {mode === "preview" ? "Preview" : "Edit"}
              </button>
            ))}
          </div>
        ) : (
          <span className="text-muted-foreground text-xs">Edit the code, then save a version</span>
        )}
        <div className="flex items-center gap-1.5">
          {dirty ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-7 rounded-full text-xs"
              data-testid="artifact-save"
              onClick={() => onSave(draft)}
            >
              Save as v{latest.number + 1}
            </Button>
          ) : null}
          <Button
            type="button"
            size="sm"
            className="bg-foreground text-background hover:bg-foreground/85 h-7 rounded-full text-xs"
            disabled={!edited}
            title={edited ? undefined : "Edit the text first"}
            data-testid="artifact-ask"
            onClick={askAboutEdits}
          >
            <MessageSquareQuote aria-hidden="true" /> Ask about my edits
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {isDocument && view === "preview" ? (
          <div className="mx-auto max-w-[42rem] px-6 py-6" data-testid="artifact-preview-body">
            <MarkdownView
              text={draft}
              citations={NO_CITATIONS}
              conversationId={null}
              className="text-answer font-serif"
            />
          </div>
        ) : (
          <textarea
            aria-label={`Edit ${artifact.title}`}
            data-testid="artifact-editor"
            value={draft}
            spellCheck={isDocument}
            onChange={(event) => setDraft(event.target.value)}
            className={cn(
              "block h-full min-h-[50vh] w-full resize-none bg-transparent px-5 py-4 outline-none",
              isDocument
                ? "text-answer mx-auto max-w-[42rem] font-serif"
                : "bg-code font-mono text-[0.8125rem] leading-6",
            )}
          />
        )}
      </div>
    </aside>
  );
}
