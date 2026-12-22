import { MAX_CAPTURE_CHARS, type CaptureFormat } from "@/lib/api/captures";
import { isApiError } from "@/lib/api/errors";

/** Only plain-text formats are accepted; nothing else is uploaded or parsed. */
export const CAPTURE_FILE_EXTENSIONS = [".md", ".markdown", ".txt"] as const;
export const CAPTURE_FILE_ACCEPT = ".md,.markdown,.txt,text/markdown,text/plain";
export const MAX_CAPTURE_FILE_BYTES = 1024 * 1024;

const MARKDOWN_MARKERS = [
  /^#{1,6}\s+\S/m, // heading
  /^\s*[-*+]\s+\S/m, // bullet list
  /^\s*\d+[.)]\s+\S/m, // numbered list
  /^\s*>\s+\S/m, // quote
  /^\s*```/m, // code fence
  /^\s*[-*+]\s+\[[ xX]\]\s/m, // task list
  /\*\*[^*\n]+\*\*/, // bold
  /\[[^\]\n]+\]\([^)\s]+\)/, // link
];

/** True when the text contains common Markdown markers, so it is sent as "markdown". */
export function looksLikeMarkdown(text: string): boolean {
  return MARKDOWN_MARKERS.some((marker) => marker.test(text));
}

export function formatForText(text: string): CaptureFormat {
  return looksLikeMarkdown(text) ? "markdown" : "text";
}

export interface CaptureFile {
  content: string;
  fileName: string;
  title: string;
  format: CaptureFormat;
}

export class CaptureFileError extends Error {
  override name = "CaptureFileError";
}

function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot < 0 ? "" : name.slice(dot).toLowerCase();
}

function readText(file: File): Promise<string> {
  if (typeof file.text === "function") return file.text();
  // Older engines (and jsdom) lack Blob.text().
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
    reader.onerror = () => reject(new CaptureFileError("That file could not be read."));
    reader.readAsText(file);
  });
}

/** Reads an accepted file in the browser. Throws CaptureFileError with a user-facing message. */
export async function readCaptureFile(file: File): Promise<CaptureFile> {
  const extension = extensionOf(file.name);
  if (!(CAPTURE_FILE_EXTENSIONS as readonly string[]).includes(extension)) {
    throw new CaptureFileError(
      "Only text and Markdown files (.md, .markdown, .txt) can be imported.",
    );
  }
  if (file.size > MAX_CAPTURE_FILE_BYTES) {
    throw new CaptureFileError("That file is larger than 1 MB. Split it into smaller files.");
  }
  const content = await readText(file);
  if (content.trim() === "") throw new CaptureFileError("That file is empty.");
  if (content.length > MAX_CAPTURE_CHARS) {
    throw new CaptureFileError("That file has more than 100,000 characters. Split it up first.");
  }
  return {
    content,
    fileName: file.name,
    title: file.name.slice(0, file.name.length - extension.length).trim() || file.name,
    format: extension === ".txt" ? "text" : "markdown",
  };
}

/** User-facing copy for a failed capture. A 503 carries a server message safe to show. */
export function captureErrorMessage(error: unknown): string {
  if (error instanceof CaptureFileError) return error.message;
  if (isApiError(error)) {
    if (error.code === "capture_unavailable") {
      return error.message || "Capture is not available on this server right now.";
    }
    if (error.code === "invalid_content" || error.kind === "validation") {
      return "This content can't be captured. Make sure it isn't empty and is under 100,000 characters.";
    }
    if (error.kind === "forbidden") {
      return "You have view-only access to this workspace, so you can't add pages.";
    }
    if (error.kind === "network")
      return "Can't reach Devasya. Check your connection and try again.";
    if (error.status === 503 && error.message) return error.message;
  }
  return "The capture could not be saved. Please try again.";
}
