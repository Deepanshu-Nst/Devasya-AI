import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { Message } from "@/lib/api/ask-schemas";

import { AssistantMessage } from "./message-view";
import { askFailure } from "./messages";
import { SourceList } from "./source-list";
import { AskFailureNotice } from "./thread";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const ID = "11111111-1111-4111-8111-111111111111";

const abstained: Message = {
  id: ID,
  role: "assistant",
  content: "",
  status: "completed",
  error_code: null,
  created_at: "2025-01-01T00:00:00Z",
  completed_at: "2025-01-01T00:00:01Z",
  citations: [],
  metadata: { insufficient_evidence: true, confidence: "none" },
};

describe("askFailure", () => {
  it("names retrieval failures as a search problem", () => {
    for (const code of ["retrieval_timeout", "semantic_search_unavailable"]) {
      const failure = askFailure(code);
      expect(failure.kind).toBe("retrieval");
      expect(failure.title).toBe("Devasya couldn't search your workspace right now");
      expect(failure.retryable).toBe(true);
    }
  });

  it("names provider failures as an answer-service problem", () => {
    for (const code of ["llm_unavailable", "llm_timeout", "llm_empty_response", "internal_error"]) {
      expect(askFailure(code).kind).toBe("answer");
    }
    expect(askFailure("llm_rate_limited").kind).toBe("busy");
  });

  it("explains a missing provider without offering a pointless retry", () => {
    const failure = askFailure(
      undefined,
      new ApiError("x", "http", { code: "llm_not_configured" }),
    );
    expect(failure.kind).toBe("not_configured");
    expect(failure.retryable).toBe(false);
  });

  it("treats network errors as a connection problem", () => {
    expect(askFailure("network_error").detail).toContain("Check your connection");
  });
});

describe("failure versus abstention", () => {
  it("renders a failure as an alert with retry and never as 'not enough information'", async () => {
    const onRetry = vi.fn();
    render(<AskFailureNotice code="retrieval_timeout" onRetry={onRetry} />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveAttribute("data-error-kind", "retrieval");
    expect(alert).toHaveTextContent("Devasya couldn't search your workspace right now");
    expect(alert).not.toHaveTextContent("Not enough information");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalled();
  });

  it("renders an abstention as a calm answer without an alert or retry", () => {
    render(<AssistantMessage message={abstained} conversationId={null} />);
    expect(screen.getByTestId("insufficient-evidence")).toHaveTextContent(
      "Not enough information in this workspace to answer.",
    );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("labels a stored failed answer with its cause", () => {
    render(
      <AssistantMessage
        message={{ ...abstained, status: "failed", error_code: "llm_timeout", metadata: {} }}
        conversationId={null}
      />,
    );
    expect(screen.getByTestId("answer-failed")).toHaveTextContent(
      "Devasya couldn't write an answer right now",
    );
  });
});

describe("SourceList", () => {
  it("keeps rank and score out of the visible text", () => {
    render(
      <SourceList
        conversationId={null}
        citations={[
          {
            ref: "S1",
            ordinal: 1,
            page_id: ID,
            block_id: ID,
            source_block_id: null,
            source_revision: 1,
            page_title: "Atlas",
            heading_path: [],
            excerpt: "Launch is March 14.",
            route: `/pages/${ID}?block=${ID}`,
            available: true,
            explanation: { channels: ["lexical"], rank: 1, score: 0.84 },
          },
        ]}
      />,
    );
    const item = screen.getByTestId("source-item");
    expect(item).not.toHaveTextContent(/rank|score/);
    expect(item).toHaveAttribute("title", expect.stringContaining("rank 1"));
  });
});
