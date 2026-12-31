import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const list = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
const mutate = vi.hoisted(() => vi.fn());

vi.mock("../ask/use-conversations", () => ({
  useConversationList: () => list.value,
  useDeleteConversation: () => ({ mutate, reset: vi.fn(), isPending: false, isError: false }),
}));

import { ConversationsView, filterConversations } from "./conversations-view";

const item = (id: string, title: string) => ({
  id,
  title,
  created_at: "2024-01-01T00:00:00Z",
  updated_at: new Date().toISOString(),
});

const fetchNextPage = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  list.value = {
    isPending: false,
    isError: false,
    data: { pages: [{ items: [item("a", "Atlas launch plan"), item("b", "Reading list")] }] },
    hasNextPage: true,
    isFetchingNextPage: false,
    fetchNextPage,
    refetch: vi.fn(),
  };
});

describe("ConversationsView", () => {
  it("lists conversations with links and relative times", () => {
    render(<ConversationsView />);
    const rows = screen.getAllByTestId("conversation-row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByRole("link")).toHaveAttribute("href", "/ask/a");
    expect(rows[0]).toHaveTextContent("just now");
  });

  it("filters loaded items and loads more", async () => {
    const user = userEvent.setup();
    render(<ConversationsView />);
    await user.type(screen.getByTestId("conversations-filter"), "atlas");
    expect(screen.getAllByTestId("conversation-row")).toHaveLength(1);
    await user.clear(screen.getByTestId("conversations-filter"));
    await user.type(screen.getByTestId("conversations-filter"), "zzz");
    expect(screen.getByTestId("conversations-no-match")).toHaveTextContent("Load more");
    await user.click(screen.getByTestId("conversations-load-more"));
    expect(fetchNextPage).toHaveBeenCalled();
  });

  it("deletes only after confirmation", async () => {
    const user = userEvent.setup();
    render(<ConversationsView />);
    await user.click(screen.getByRole("button", { name: "Delete conversation Reading list" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete conversation?" });
    expect(mutate).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(mutate).toHaveBeenCalledWith("b", expect.anything());
  });

  it("shows an empty state with a way to start", () => {
    list.value = { ...list.value, data: { pages: [{ items: [] }] }, hasNextPage: false };
    render(<ConversationsView />);
    expect(screen.getByRole("heading", { name: "No conversations yet" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start one" })).toHaveAttribute("href", "/ask");
  });

  it("shows a retryable error", () => {
    list.value = { ...list.value, isError: true, data: undefined };
    render(<ConversationsView />);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load your conversations");
  });
});

describe("filterConversations", () => {
  it("matches every word, case-insensitively, and treats blank titles as untitled", () => {
    const items = [item("a", "Atlas Launch"), item("b", "")];
    expect(filterConversations(items, "launch atl").map((i) => i.id)).toEqual(["a"]);
    expect(filterConversations(items, "untitled").map((i) => i.id)).toEqual(["b"]);
    expect(filterConversations(items, "  ")).toHaveLength(2);
  });
});
