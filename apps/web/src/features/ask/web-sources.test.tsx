import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Citation, Message, WebSource } from "@/lib/api/ask-schemas";

import { parseInline } from "./markdown";
import { MarkdownView } from "./markdown-view";
import { AssistantMessage, answerForClipboard } from "./message-view";
import { streamReducer, IDLE } from "./stream-state";
import { webSourceMap } from "./web-sources";

const ID = "11111111-1111-4111-8111-111111111111";
const PAGE = "22222222-2222-4222-8222-222222222222";

const web = (patch: Partial<WebSource> = {}): WebSource => ({
  ref: "W1",
  title: "Launch news",
  url: "https://news.example.com/launch",
  snippet: "Atlas launches in March.",
  ...patch,
});

const citation: Citation = {
  ref: "S1",
  ordinal: 1,
  page_id: PAGE,
  block_id: null,
  source_block_id: null,
  source_revision: 1,
  page_title: "Atlas",
  heading_path: [],
  excerpt: "Launch is March 14.",
  route: `/pages/${PAGE}`,
  available: true,
};

function message(patch: Partial<Message> = {}): Message {
  return {
    id: ID,
    role: "assistant",
    content: "Atlas launches in March [S1] [W1].",
    status: "completed",
    error_code: null,
    created_at: "",
    completed_at: null,
    citations: [citation],
    metadata: { answer_mode: "workspace", web_sources: [web()] },
    ...patch,
  };
}

describe("[W#] markers", () => {
  it("parses web markers alone and mixed with workspace markers", () => {
    expect(parseInline("a [W1] b [S1, W2]")).toEqual([
      { type: "text", text: "a " },
      { type: "cite", refs: ["W1"] },
      { type: "text", text: " b " },
      { type: "cite", refs: ["S1", "W2"] },
    ]);
  });

  it("renders a web source as an external link chip that opens in a new tab", () => {
    render(
      <MarkdownView
        text="See [W1]."
        citations={new Map()}
        webSources={webSourceMap([web()])}
        conversationId={null}
      />,
    );
    const chip = screen.getByTestId("web-citation-chip");
    expect(chip).toHaveTextContent("W1");
    expect(chip).toHaveAttribute("href", "https://news.example.com/launch");
    expect(chip).toHaveAttribute("target", "_blank");
    expect(chip).toHaveAttribute("rel", "noopener noreferrer");
    expect(chip).toHaveAccessibleName("Web source W1: Launch news (opens in a new tab)");
  });

  it.each(["javascript:alert(1)", "data:text/html,<b>x</b>", "/relative", "ftp://x.test/a"])(
    "never links an unsafe URL (%s)",
    (url) => {
      render(
        <MarkdownView
          text="See [W1]."
          citations={new Map()}
          webSources={webSourceMap([web({ url })])}
          conversationId={null}
        />,
      );
      expect(screen.queryByTestId("web-citation-chip")).toBeNull();
      expect(screen.getByTestId("web-citation-unsafe")).toHaveTextContent("[W1]");
      expect(document.querySelector("a")).toBeNull();
    },
  );

  it("keeps an unknown web marker as inert text", () => {
    render(<MarkdownView text="See [W3]." citations={new Map()} conversationId={null} />);
    expect(screen.queryByTestId("web-citation-chip")).toBeNull();
    expect(screen.getByText("[W3]")).toBeInTheDocument();
  });

  it("keeps [S1] workspace chips unchanged beside web chips", () => {
    render(<AssistantMessage message={message()} conversationId={ID} />);
    const answer = screen.getByTestId("assistant-message");
    expect(within(answer).getByTestId("citation-chip")).toHaveAttribute(
      "href",
      `/pages/${PAGE}?conversation=${ID}`,
    );
    expect(within(answer).getByTestId("web-citation-chip")).toHaveAttribute(
      "href",
      "https://news.example.com/launch",
    );
  });

  it("lists the web sources under the answer", () => {
    render(<AssistantMessage message={message()} conversationId={ID} />);
    const list = screen.getByTestId("web-sources");
    expect(list).toHaveAccessibleName("Web sources");
    const item = within(list).getByTestId("web-source-item");
    expect(item).toHaveTextContent("Launch news");
    expect(item).toHaveTextContent("news.example.com");
    const link = within(item).getByRole("link", { name: "Launch news" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("shows no web sources list for answers without them", () => {
    render(<AssistantMessage message={message({ metadata: {} })} conversationId={ID} />);
    expect(screen.queryByTestId("web-sources")).toBeNull();
  });

  it("strips web markers from the copied answer", () => {
    expect(answerForClipboard("A [W1]. B [S1, W2].")).toBe("A. B.");
  });

  it("moves web sources sent beside the final message into its metadata", () => {
    const started = streamReducer(IDLE, { type: "start", question: "Q", conversationId: null });
    const done = streamReducer(started, {
      type: "event",
      event: {
        type: "done",
        data: { message: message({ metadata: {} }), web_sources: [web()] },
      },
    });
    expect(done.final?.metadata.web_sources).toEqual([web()]);
  });
});
