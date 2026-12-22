"use client";

import { FileUp, Save } from "lucide-react";
import Link from "next/link";
import { useId, useRef, useState, type ChangeEvent, type KeyboardEvent } from "react";

import { Button } from "@devasya/ui/components/button";
import { Input } from "@devasya/ui/components/input";

import {
  MAX_CAPTURE_CHARS,
  MAX_CAPTURE_TITLE_CHARS,
  type CaptureInput,
  type CaptureResult,
} from "@/lib/api/captures";

import { useCapabilities } from "../workspace/use-capabilities";
import { canEditRole, useWorkspaceScope } from "../workspace/use-workspace";
import {
  CAPTURE_FILE_ACCEPT,
  captureErrorMessage,
  looksLikeMarkdown,
  readCaptureFile,
} from "./capture";
import { useCapture } from "./use-capture";

/** Quick note (title, text, Markdown toggle) and text/Markdown file import. */
export function CaptureForm() {
  const scope = useWorkspaceScope();
  const capabilities = useCapabilities();
  const capture = useCapture();
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  /** null = detect from the text; true/false once the user sets the toggle. */
  const [markdownChoice, setMarkdownChoice] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<CaptureResult | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const titleId = useId();
  const contentId = useId();
  const hintId = useId();

  const canEdit = scope !== null && canEditRole(scope.role);
  const cap = capabilities.data?.capture;
  const unavailableReason =
    !canEdit && scope
      ? "You have view-only access to this workspace, so you can't add pages."
      : cap && !cap.available
        ? (cap.reason ?? "Capture isn't available right now.")
        : null;
  const markdown = markdownChoice ?? looksLikeMarkdown(content);
  const tooLong = content.length > MAX_CAPTURE_CHARS;
  // The workspace is still loading: nothing can be saved yet (no silent failure).
  const ready = scope !== null;
  const canSave =
    ready &&
    unavailableReason === null &&
    content.trim().length > 0 &&
    !tooLong &&
    !capture.isPending;

  function send(input: CaptureInput, reset: boolean) {
    setError(null);
    setSaved(null);
    capture.mutate(input, {
      onSuccess: (result) => {
        setSaved(result);
        if (reset) {
          setTitle("");
          setContent("");
          setMarkdownChoice(null);
        }
      },
      onError: (cause) => setError(captureErrorMessage(cause)),
    });
  }

  function save() {
    if (!canSave) return;
    send({ content, title, format: markdown ? "markdown" : "text", source: "note" }, true);
  }

  async function onFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (!ready) {
      setError("Your workspace is still loading. Try again in a moment.");
      return;
    }
    setError(null);
    setSaved(null);
    try {
      const read = await readCaptureFile(file);
      send(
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
      save();
    }
  }

  return (
    <form
      aria-label="New capture"
      data-testid="capture-form"
      className="bg-surface flex flex-col gap-3 rounded-xl border p-4"
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      <div className="flex flex-col gap-1.5">
        <label htmlFor={titleId} className="text-sm font-medium">
          Title <span className="text-muted-foreground font-normal">(optional)</span>
        </label>
        <Input
          id={titleId}
          value={title}
          maxLength={MAX_CAPTURE_TITLE_CHARS}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="Devasya picks one from the first line if you leave this empty"
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={contentId} className="text-sm font-medium">
          Note
        </label>
        <textarea
          id={contentId}
          value={content}
          onChange={(event) => {
            setContent(event.target.value);
            if (saved) setSaved(null);
          }}
          onKeyDown={onKeyDown}
          rows={6}
          aria-describedby={hintId}
          aria-invalid={tooLong}
          placeholder="Write or paste anything: meeting notes, ideas, a list…"
          className="bg-surface-muted placeholder:text-muted-foreground focus-visible:ring-ring min-h-32 resize-y rounded-md border px-3 py-2 text-sm outline-none focus-visible:ring-2"
        />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={markdown}
              onChange={(event) => setMarkdownChoice(event.target.checked)}
              className="accent-accent size-4"
            />
            Markdown
          </label>
          <input
            ref={fileRef}
            type="file"
            accept={CAPTURE_FILE_ACCEPT}
            className="sr-only"
            tabIndex={-1}
            aria-hidden="true"
            data-testid="capture-file"
            onChange={(event) => void onFile(event)}
          />
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={!ready || unavailableReason !== null || capture.isPending}
            onClick={() => fileRef.current?.click()}
          >
            <FileUp aria-hidden="true" />
            Import file
          </Button>
          <span className="text-muted-foreground text-xs">Text and Markdown files, up to 1 MB</span>
        </div>
        <Button type="submit" disabled={!canSave} data-testid="capture-submit">
          <Save aria-hidden="true" />
          {capture.isPending ? "Saving…" : "Save as page"}
        </Button>
      </div>
      <p
        id={hintId}
        className={`text-xs ${tooLong ? "text-destructive" : "text-muted-foreground"}`}
      >
        {tooLong
          ? `Notes can be up to ${MAX_CAPTURE_CHARS.toLocaleString("en-US")} characters.`
          : "Ctrl+Enter to save."}
      </p>
      {unavailableReason ? (
        <p className="text-muted-foreground text-sm" data-testid="capture-unavailable">
          {unavailableReason}
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="text-destructive text-sm" data-testid="capture-error">
          {error}
        </p>
      ) : null}
      {saved ? (
        <p role="status" className="text-sm" data-testid="capture-saved">
          Saved as a new page: <span className="font-medium">{saved.title || "Untitled"}</span>.{" "}
          <Link
            href={`/pages/${saved.page_id}`}
            className="text-accent font-medium underline-offset-4 hover:underline"
          >
            Open page
          </Link>
        </p>
      ) : null}
    </form>
  );
}
