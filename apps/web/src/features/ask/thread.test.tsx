import { describe, expect, it } from "vitest";

import type { Message } from "@/lib/api/ask-schemas";

import { heardText } from "./thread";

function user(content: string, metadata: Message["metadata"] = {}): Message {
  return {
    id: "11111111-1111-4111-8111-111111111111",
    role: "user",
    content,
    status: "completed",
    error_code: null,
    created_at: "2025-01-01T00:00:00Z",
    completed_at: "2025-01-01T00:00:00Z",
    citations: [],
    metadata,
  };
}

describe("heardText", () => {
  it("shows the original transcript only when it differs from what was done", () => {
    expect(heardText(user("Save: call Anna", { original_text: "Save: call Ana" }))).toBe(
      "Save: call Ana",
    );
    expect(heardText(user("Save: x", { original_text: " Save: x " }))).toBeNull();
    expect(heardText(user("Save: x"))).toBeNull();
  });
});
