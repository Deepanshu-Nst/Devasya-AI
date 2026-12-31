import { beforeEach, describe, expect, it, vi } from "vitest";

const request = vi.hoisted(() => vi.fn());
vi.mock("./client", () => ({ api: { request } }));

import { captureUploadResultSchema, uploadCaptureFile } from "./captures";

const result = {
  page_id: "22222222-2222-4222-8222-222222222222",
  title: "Report",
  origin: "import",
  block_count: 2,
  created_at: "2026-01-01T00:00:00Z",
  file_type: "pdf",
  truncated: false,
};

beforeEach(() => {
  request.mockReset();
  request.mockResolvedValue(result);
});

describe("uploadCaptureFile", () => {
  it("posts the file's bytes with its own type and name", async () => {
    const file = new File(["%PDF-1.4"], "report.pdf", { type: "application/pdf" });
    await expect(uploadCaptureFile("w1", file)).resolves.toEqual(result);
    expect(request).toHaveBeenCalledWith({
      method: "POST",
      path: "/workspaces/w1/captures/upload",
      query: { filename: "report.pdf" },
      rawBody: { data: file, contentType: "application/pdf" },
      schema: captureUploadResultSchema,
    });
  });

  it("sends a generic type when the browser doesn't know the file's type", async () => {
    await uploadCaptureFile("w1", new File(["a,b"], "data.csv"));
    expect(request.mock.calls[0]?.[0].rawBody.contentType).toBe("application/octet-stream");
  });

  it("validates the upload response", () => {
    expect(captureUploadResultSchema.safeParse(result).success).toBe(true);
    expect(captureUploadResultSchema.safeParse({ ...result, file_type: "exe" }).success).toBe(
      false,
    );
  });
});
