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
