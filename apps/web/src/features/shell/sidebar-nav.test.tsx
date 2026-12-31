import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@devasya/ui/components/tooltip";

const pathname = vi.hoisted(() => ({ value: "/ask" }));
const changesets = vi.hoisted(() => ({
  value: { data: undefined } as { data?: { items: unknown[]; next_cursor: string | null } },
}));
const conversations = vi.hoisted(() => ({
  value: { data: undefined, isError: false } as {
    data?: { pages: { items: { id: string; title: string }[] }[] };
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
import { NewConversationButton, RecentConversations } from "./recent-conversations";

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
  const items = Array.from({ length: 10 }, (_, i) => ({ id: `c${i}`, title: `Chat ${i}` }));

  it("renders nothing when there are no conversations", () => {
    conversations.value = { data: { pages: [{ items: [] }] }, isError: false };
    const { container } = wrap(<RecentConversations />);
    expect(container).toBeEmptyDOMElement();
  });

  it("lists up to eight conversations and highlights the open one", () => {
    pathname.value = "/ask/c2";
    conversations.value = { data: { pages: [{ items }] }, isError: false };
    wrap(<RecentConversations />);
    const links = screen.getAllByTestId("recent-conversation");
    expect(links).toHaveLength(8);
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

  it("shows one quiet line on error", () => {
    conversations.value = { isError: true };
    wrap(<RecentConversations />);
    expect(screen.getByTestId("recent-conversations-error")).toBeInTheDocument();
  });
});

describe("NewConversationButton", () => {
  it("links to the chat, also when collapsed", () => {
    const { rerender } = wrap(<NewConversationButton />);
    expect(screen.getByRole("link", { name: "New conversation" })).toHaveAttribute("href", "/ask");
    rerender(
      <TooltipProvider>
        <NewConversationButton collapsed />
      </TooltipProvider>,
    );
    expect(screen.getByRole("link", { name: "New conversation" })).toHaveAttribute("href", "/ask");
  });
});
