import { MAX_CAPTURE_CHARS, MAX_UPLOAD_BYTES, type CaptureFormat } from "@/lib/api/captures";
import { isApiError } from "@/lib/api/errors";

/** Plain-text formats are read in the browser and sent as text. */
export const CAPTURE_FILE_EXTENSIONS = [".md", ".markdown", ".txt"] as const;
/** Documents uploaded as-is; the server extracts their text (nothing is parsed here). */
export const UPLOAD_FILE_EXTENSIONS = [".pdf", ".docx", ".csv", ".html", ".htm"] as const;
export const CAPTURE_FILE_ACCEPT = [
  ...CAPTURE_FILE_EXTENSIONS,
  ...UPLOAD_FILE_EXTENSIONS,
  "text/markdown",
  "text/plain",
  "application/pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "text/csv",
  "text/html",
].join(",");
export const MAX_CAPTURE_FILE_BYTES = 1024 * 1024;
export const MAX_UPLOAD_FILE_BYTES = MAX_UPLOAD_BYTES;

const UNSUPPORTED_FILE =
  "This file type can't be imported. Use PDF, Word (.docx), text (.txt), Markdown (.md), CSV or HTML.";
const UPLOAD_TOO_LARGE = "That file is larger than 10 MB. Split it into smaller files.";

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

/**
 * How an attached file is saved: text and Markdown are read here ("read"), documents are
 * sent to the upload endpoint ("upload"). Throws CaptureFileError for anything else.
 */
export function captureFileRoute(file: File): "read" | "upload" {
  const extension = extensionOf(file.name);
  if ((CAPTURE_FILE_EXTENSIONS as readonly string[]).includes(extension)) return "read";
  if (!(UPLOAD_FILE_EXTENSIONS as readonly string[]).includes(extension)) {
    throw new CaptureFileError(UNSUPPORTED_FILE);
  }
  if (file.size === 0) throw new CaptureFileError("That file is empty.");
  if (file.size > MAX_UPLOAD_FILE_BYTES) throw new CaptureFileError(UPLOAD_TOO_LARGE);
  return "upload";
}

/** Reads a text or Markdown file in the browser. Throws CaptureFileError with a user-facing message. */
export async function readCaptureFile(file: File): Promise<CaptureFile> {
  const extension = extensionOf(file.name);
  if (!(CAPTURE_FILE_EXTENSIONS as readonly string[]).includes(extension)) {
    throw new CaptureFileError(UNSUPPORTED_FILE);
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

const UPLOAD_ERRORS: Record<string, string> = {
  file_too_large: UPLOAD_TOO_LARGE,
  unsupported_file_type: UNSUPPORTED_FILE,
  invalid_file: "This file can't be read. Check that it isn't damaged and its extension is right.",
  file_encrypted: "This file is password-protected. Remove the password and try again.",
  no_text_found: "No text was found in this file, so there is nothing to save.",
};

/** User-facing copy for a failed capture. A 503 carries a server message safe to show. */
export function captureErrorMessage(error: unknown): string {
  if (error instanceof CaptureFileError) return error.message;
  if (isApiError(error)) {
    const upload = UPLOAD_ERRORS[error.code ?? ""];
    // The server's messages for these are plain English and never contain file content.
    if (upload) return error.message || upload;
    if (error.status === 413) return UPLOAD_TOO_LARGE;
    if (error.status === 415) return UNSUPPORTED_FILE;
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
