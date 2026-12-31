import { z } from "zod";

import { api } from "./client";

const id = z.guid();

export const MAX_CAPTURE_CHARS = 100_000;
export const MAX_CAPTURE_TITLE_CHARS = 200;

export type CaptureFormat = "text" | "markdown";
export type CaptureSource = "note" | "file";

export interface CaptureInput {
  content: string;
  title?: string;
  format: CaptureFormat;
  source: CaptureSource;
  file_name?: string;
}

export const captureResultSchema = z.object({
  page_id: id,
  title: z.string(),
  origin: z.enum(["capture", "import"]),
  block_count: z.number(),
  created_at: z.string(),
});
export type CaptureResult = z.infer<typeof captureResultSchema>;

/** POST /workspaces/{ws}/captures: turns a note or a text file into a new page. */
export function createCapture(workspaceId: string, input: CaptureInput): Promise<CaptureResult> {
  const body: Record<string, unknown> = {
    content: input.content,
    format: input.format,
    source: input.source,
  };
  const title = input.title?.trim();
  if (title) body.title = title.slice(0, MAX_CAPTURE_TITLE_CHARS);
  if (input.file_name) body.file_name = input.file_name;
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/captures`,
    body,
    schema: captureResultSchema,
  });
}

/** Largest file the upload endpoint accepts (server default CAPTURE_UPLOAD_MAX_BYTES). */
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

export const captureUploadResultSchema = captureResultSchema.extend({
  file_type: z.enum(["pdf", "docx", "markdown", "text", "csv", "html"]),
  /** True when only the first part of a long document was saved. */
  truncated: z.boolean(),
});
export type CaptureUploadResult = z.infer<typeof captureUploadResultSchema>;

/**
 * POST /workspaces/{ws}/captures/upload: the file's bytes as the body (not multipart). The
 * server extracts the text (PDF, Word, CSV, HTML, text, Markdown) and saves it as a page.
 */
export function uploadCaptureFile(workspaceId: string, file: File): Promise<CaptureUploadResult> {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/captures/upload`,
    query: { filename: file.name },
    rawBody: { data: file, contentType: file.type || "application/octet-stream" },
    schema: captureUploadResultSchema,
  });
}
