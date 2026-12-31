import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api/errors";

import {
  CAPTURE_FILE_ACCEPT,
  CaptureFileError,
  captureErrorMessage,
  captureFileRoute,
  readCaptureFile,
} from "./capture";

function sized(file: File, size: number): File {
  Object.defineProperty(file, "size", { value: size });
  return file;
}

describe("CAPTURE_FILE_ACCEPT", () => {
  it("lists the document extensions and their MIME types", () => {
    const accepted = CAPTURE_FILE_ACCEPT.split(",");
    for (const item of [
      ".md",
      ".markdown",
      ".txt",
      ".pdf",
      ".docx",
      ".csv",
      ".html",
      ".htm",
      "application/pdf",
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      "text/csv",
      "text/html",
      "text/markdown",
      "text/plain",
    ]) {
      expect(accepted).toContain(item);
    }
  });
});

describe("captureFileRoute", () => {
  it("reads text files here and uploads documents", () => {
    expect(captureFileRoute(new File(["x"], "notes.md"))).toBe("read");
    expect(captureFileRoute(new File(["x"], "notes.TXT"))).toBe("read");
    for (const name of ["a.pdf", "a.DOCX", "a.csv", "a.html", "a.htm"]) {
      expect(captureFileRoute(new File(["x"], name))).toBe("upload");
    }
  });

  it("refuses other types, empty files and files over 10 MB with plain words", () => {
    expect(() => captureFileRoute(new File(["x"], "photo.png"))).toThrow(
      /This file type can't be imported\. Use PDF, Word \(\.docx\)/,
    );
    expect(() => captureFileRoute(new File(["x"], "old.doc"))).toThrow(CaptureFileError);
    expect(() => captureFileRoute(new File([], "empty.pdf"))).toThrow("That file is empty.");
    expect(() => captureFileRoute(sized(new File(["x"], "big.pdf"), 10 * 1024 * 1024 + 1))).toThrow(
      "That file is larger than 10 MB. Split it into smaller files.",
    );
  });
});

describe("readCaptureFile", () => {
  it("keeps reading text and Markdown files in the browser", async () => {
    await expect(readCaptureFile(new File(["# Plan"], "plan.md"))).resolves.toEqual({
      content: "# Plan",
      fileName: "plan.md",
      title: "plan",
      format: "markdown",
    });
    await expect(readCaptureFile(new File(["hello"], "a.txt"))).resolves.toMatchObject({
      format: "text",
    });
  });

  it("does not read documents in the browser", async () => {
    await expect(readCaptureFile(new File(["%PDF-"], "a.pdf"))).rejects.toThrow(
      /can't be imported/,
    );
  });
});

describe("captureErrorMessage", () => {
  it("shows the server's plain reason for upload errors", () => {
    const error = new ApiError(
      "This PDF has no selectable text, so there is nothing to import.",
      "validation",
      {
        status: 422,
        code: "no_text_found",
      },
    );
    expect(captureErrorMessage(error)).toBe(
      "This PDF has no selectable text, so there is nothing to import.",
    );
  });

  it("falls back to plain words without an envelope", () => {
    expect(
      captureErrorMessage(new ApiError("API responded with HTTP 413", "http", { status: 413 })),
    ).toBe("That file is larger than 10 MB. Split it into smaller files.");
    expect(captureErrorMessage(new ApiError("x", "http", { status: 415 }))).toMatch(
      /can't be imported/,
    );
    expect(
      captureErrorMessage(new ApiError("", "validation", { status: 422, code: "invalid_file" })),
    ).toMatch(/can't be read/);
  });

  it("keeps the existing capture messages", () => {
    expect(captureErrorMessage(new ApiError("x", "forbidden", { status: 403 }))).toMatch(
      /view-only access/,
    );
    expect(
      captureErrorMessage(
        new ApiError("x", "validation", { status: 422, code: "invalid_content" }),
      ),
    ).toMatch(/can't be captured/);
  });
});
