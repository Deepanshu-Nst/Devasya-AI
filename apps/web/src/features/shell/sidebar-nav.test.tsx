import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@devasya/ui/components/tooltip";

const pathname = vi.hoisted(() => ({ value: "/ask" }));
const changesets = vi.hoisted(() => ({
  value: { data: undefined } as { data?: { items: unknown[]; next_cursor: string | null } },
}));
const conversations = vi.hoisted(() => ({
  value: { data: undefined, isError: false } as {
    data?: { pages: { items: { id: string; title: string; updated_at?: string }[] }[] };
    isError: boolean;
  },
}));

vi.mock("next/navigation", () => ({ usePathname: () => pathname.value }));
vi.mock("../changesets/use-changesets", () => ({
  useChangesetList: () => changesets.value,
}));
vi.mock("../ask/use-conversations", () => ({
  useConversationList: () => conversations.value,
}));

import { NavList } from "./nav-list";
import { NewConversationButton, RecentConversations, SidebarSearch } from "./recent-conversations";

const wrap = (ui: ReactNode) => render(<TooltipProvider>{ui}</TooltipProvider>);

beforeEach(() => {
  pathname.value = "/ask";
  changesets.value = { data: { items: [], next_cursor: null } };
  conversations.value = { data: undefined, isError: false };
});

describe("NavList", () => {
  it("shows Home, Conversations, Pages and Search, with Home active on the chat", () => {
    wrap(<NavList />);
    const nav = screen.getByRole("navigation", { name: "Primary" });
    expect(
      within(nav)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Home", "Conversations", "Pages", "Search"]);
    expect(screen.getByTestId("nav-home")).toHaveAttribute("href", "/ask");
    expect(screen.getByTestId("nav-home")).toHaveAttribute("aria-current", "page");
    expect(screen.queryByTestId("nav-review")).toBeNull();
  });

  it("selects only the Recent row inside a listed conversation", () => {
    pathname.value = "/ask/c1";
    conversations.value = {
      data: { pages: [{ items: [{ id: "c1", title: "Chat 1" }] }] },
      isError: false,
    };
    const { container } = wrap(
      <>
        <NavList />
        <RecentConversations />
      </>,
    );
    expect(screen.getByTestId("nav-home")).not.toHaveAttribute("aria-current");
    expect(screen.getByTestId("nav-conversations")).not.toHaveAttribute("aria-current");
    expect(screen.getByTestId("recent-conversation")).toHaveAttribute("aria-current", "page");
    expect(container.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
  });

  it("selects Conversations inside a conversation that is not under Recent", () => {
    pathname.value = "/ask/old";
    conversations.value = {
      data: { pages: [{ items: [{ id: "c1", title: "Chat 1" }] }] },
      isError: false,
    };
    const { container } = wrap(
      <>
        <NavList />
        <RecentConversations />
      </>,
    );
    expect(screen.getByTestId("nav-home")).not.toHaveAttribute("aria-current");
    expect(screen.getByTestId("nav-conversations")).toHaveAttribute("aria-current", "page");
    expect(container.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
  });

  it("selects Conversations in the collapsed sidebar, where Recent is hidden", () => {
    pathname.value = "/ask/c1";
    conversations.value = {
      data: { pages: [{ items: [{ id: "c1", title: "Chat 1" }] }] },
      isError: false,
    };
    wrap(<NavList collapsed />);
    expect(screen.getByTestId("nav-conversations")).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("nav-home")).not.toHaveAttribute("aria-current");
  });

  it("adds Review with a count while changes wait", () => {
    changesets.value = { data: { items: [{}, {}], next_cursor: null } };
    wrap(<NavList />);
    const review = screen.getByTestId("nav-review");
    expect(review).toHaveAttribute("href", "/review");
    expect(review).toHaveAccessibleName("Review, 2 waiting");
    expect(screen.getByTestId("nav-badge-review")).toHaveTextContent("2");
  });
});

describe("RecentConversations", () => {
  const items = Array.from({ length: 35 }, (_, i) => ({ id: `c${i}`, title: `Chat ${i}` }));

  it("renders nothing when there are no conversations", () => {
    conversations.value = { data: { pages: [{ items: [] }] }, isError: false };
    const { container } = wrap(<RecentConversations />);
    expect(container).toBeEmptyDOMElement();
  });

  it("lists up to thirty conversations and highlights the open one", () => {
    pathname.value = "/ask/c2";
    conversations.value = { data: { pages: [{ items }] }, isError: false };
    wrap(<RecentConversations />);
    const links = screen.getAllByTestId("recent-conversation");
    expect(links).toHaveLength(30);
    expect(links[0]).toHaveAttribute("href", "/ask/c0");
    expect(links[2]).toHaveAttribute("aria-current", "page");
    expect(links[0]).not.toHaveAttribute("aria-current");
  });

  it("names untitled conversations", () => {
    conversations.value = {
      data: { pages: [{ items: [{ id: "x", title: " " }] }] },
      isError: false,
    };
    wrap(<RecentConversations />);
    expect(screen.getByTestId("recent-conversation")).toHaveTextContent("Untitled conversation");
  });

  it("groups conversations by last activity, newest group first", () => {
    const now = new Date();
    const daysAgo = (days: number) =>
      new Date(now.getFullYear(), now.getMonth(), now.getDate() - days, 12).toISOString();
    conversations.value = {
      data: {
        pages: [
          {
            items: [
              { id: "t", title: "Today chat", updated_at: now.toISOString() },
              { id: "y", title: "Yesterday chat", updated_at: daysAgo(1) },
              { id: "w", title: "Week chat", updated_at: daysAgo(4) },
              { id: "m", title: "Month chat", updated_at: daysAgo(20) },
              { id: "o", title: "Old chat", updated_at: daysAgo(90) },
            ],
          },
        ],
      },
      isError: false,
    };
    wrap(<RecentConversations />);
    const nav = screen.getByRole("navigation", { name: "Recent conversations" });
    expect(
      within(nav)
        .getAllByRole("heading")
        .map((heading) => heading.textContent),
    ).toEqual(["Today", "Yesterday", "Previous 7 days", "Previous 30 days", "Older"]);
    expect(screen.getAllByTestId("recent-conversation").map((link) => link.textContent)).toEqual([
      "Today chat",
      "Yesterday chat",
      "Week chat",
      "Month chat",
      "Old chat",
    ]);
  });

  it("filters by title across every loaded conversation", () => {
    conversations.value = { data: { pages: [{ items }] }, isError: false };
    // Every word must appear in the title; this includes items past the first thirty.
    const { rerender } = wrap(<RecentConversations filter="chat 3" />);
    expect(screen.getAllByTestId("recent-conversation").map((link) => link.textContent)).toEqual([
      "Chat 3",
      "Chat 13",
      "Chat 23",
      "Chat 30",
      "Chat 31",
      "Chat 32",
      "Chat 33",
      "Chat 34",
    ]);
    rerender(
      <TooltipProvider>
        <RecentConversations filter="nothing like this" />
      </TooltipProvider>,
    );
    expect(screen.queryAllByTestId("recent-conversation")).toHaveLength(0);
    expect(screen.getByTestId("sidebar-search-empty")).toHaveTextContent("nothing like this");
  });

  it("does not select an older match found by search, so one entry stays selected", () => {
    pathname.value = "/ask/c33";
    conversations.value = { data: { pages: [{ items }] }, isError: false };
    const { container } = wrap(
      <>
        <NavList />
        <RecentConversations filter="chat 33" />
      </>,
    );
    expect(screen.getByTestId("recent-conversation")).not.toHaveAttribute("aria-current");
    expect(screen.getByTestId("nav-conversations")).toHaveAttribute("aria-current", "page");
    expect(container.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
  });

  it("shows one quiet line on error", () => {
    conversations.value = { isError: true };
    wrap(<RecentConversations />);
    expect(screen.getByTestId("recent-conversations-error")).toBeInTheDocument();
  });
});

describe("NewConversationButton", () => {
  it("links to the chat, also when collapsed", () => {
    const { rerender } = wrap(<NewConversationButton />);
    expect(screen.getByRole("link", { name: "New chat" })).toHaveAttribute("href", "/ask");
    expect(screen.getByTestId("sidebar-new-conversation")).toHaveTextContent("New chat");
    rerender(
      <TooltipProvider>
        <NewConversationButton collapsed />
      </TooltipProvider>,
    );
    expect(screen.getByRole("link", { name: "New chat" })).toHaveAttribute("href", "/ask");
  });
});

describe("SidebarSearch", () => {
  it("is a labelled search field that clears on Escape", async () => {
    const onChange = vi.fn();
    wrap(<SidebarSearch value="plan" onChange={onChange} />);
    const field = screen.getByRole("searchbox", { name: "Search conversations" });
    field.focus();
    await userEvent.keyboard("{Escape}");
    expect(onChange).toHaveBeenCalledWith("");
  });
});
