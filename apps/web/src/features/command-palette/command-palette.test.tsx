import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api/errors";
import type { SearchResponse } from "@/lib/api/search-schemas";
import { useUiStore } from "@/stores/ui-store";

import { CommandPalette, openCommandPalette } from "./command-palette";
import { highlightParts, matchesCommand, PALETTE_NAV } from "./palette-commands";

const push = vi.fn();
const setTheme = vi.fn();
const searchWorkspace = vi.fn();
const createPage = vi.fn();

const WS = "22222222-2222-4222-8222-222222222222";
const PAGE = "33333333-3333-4333-8333-333333333333";
const BLOCK = "44444444-4444-4444-8444-444444444444";

const workspace = {
  value: null as null | { status: "ready"; workspace: { id: string; role: string } },
};

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next-themes", () => ({ useTheme: () => ({ setTheme }) }));
vi.mock("@/features/workspace/workspace-provider", () => ({
  useOptionalWorkspaceState: () => workspace.value,
}));
vi.mock("@/features/workspace/use-workspace", () => ({
  useWorkspaceScope: () =>
    workspace.value
      ? { userId: "u1", workspaceId: WS, role: workspace.value.workspace.role }
      : null,
  canEditRole: (role: string) => role === "owner" || role === "editor",
}));
vi.mock("@/lib/api/search", () => ({
  searchWorkspace: (...args: unknown[]) => searchWorkspace(...args),
}));
vi.mock("@/lib/api/endpoints", () => ({
  createPage: (...args: unknown[]) => createPage(...args),
}));

function response(overrides: Partial<SearchResponse["diagnostics"]> = {}): SearchResponse {
  return {
    results: [
      {
        rank: 1,
        block_id: BLOCK,
        source_block_id: null,
        page_id: PAGE,
        page_title: "Project Atlas",
        heading_path: ["Plan", "Launch"],
        block_type: "paragraph",
        excerpt: "The Atlas launch moves to March 14.",
        source_revision: 1,
        scores: { lexical_rank: 1, semantic_rank: 1, rrf: 0.5, rerank: 0.9 },
        citation: {
          page_id: PAGE,
          block_id: BLOCK,
          source_block_id: null,
          route: `/pages/${PAGE}?workspace=${WS}&block=${BLOCK}`,
        },
      },
    ],
    diagnostics: {
      lexical_candidates: 1,
      semantic_candidates: 1,
      fused_candidates: 1,
      reranked: true,
      semantic_available: true,
      timings_ms: {},
      ...overrides,
    },
  };
}

function renderPalette(client = new QueryClient()) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return render(<CommandPalette />, { wrapper });
}

beforeEach(() => {
  push.mockClear();
  setTheme.mockClear();
  searchWorkspace.mockReset();
  createPage.mockReset();
  workspace.value = null;
  useUiStore.setState({ paletteOpen: false });
});

describe("CommandPalette", () => {
  it("is closed initially", () => {
    renderPalette();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("opens on Ctrl+K and lists the main destinations, New conversation and themes", async () => {
    const user = userEvent.setup();
    renderPalette();
    await user.keyboard("{Control>}k{/Control}");

    const dialog = await screen.findByRole("dialog");
    for (const item of PALETTE_NAV) {
      expect(
        within(dialog).getByRole("option", { name: `Go to ${item.label}` }),
      ).toBeInTheDocument();
    }
    expect(within(dialog).getByRole("option", { name: "New conversation" })).toBeInTheDocument();
    expect(
      within(dialog).queryByRole("option", {
        name: /Databases|Daily Brief|Agents|Talk|Knowledge graph|Capture|Responsible AI|Evaluation/,
      }),
    ).toBeNull();
    expect(
      within(dialog).getByRole("option", { name: "Switch to dark theme" }),
    ).toBeInTheDocument();
  });

  it("opens through openCommandPalette()", async () => {
    renderPalette();
    openCommandPalette();
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("navigates and closes when a command is chosen", async () => {
    const user = userEvent.setup();
    renderPalette();
    await user.keyboard("{Control>}k{/Control}");
    await user.click(await screen.findByRole("option", { name: "Go to Review" }));

    expect(push).toHaveBeenCalledWith("/review");
    expect(useUiStore.getState().paletteOpen).toBe(false);
  });

  it("applies a theme command", async () => {
    const user = userEvent.setup();
    renderPalette();
    await user.keyboard("{Meta>}k{/Meta}");
    await user.click(await screen.findByRole("option", { name: "Switch to dark theme" }));
    expect(setTheme).toHaveBeenCalledWith("dark");
  });

  it("starts a new conversation", async () => {
    const user = userEvent.setup();
    renderPalette();
    openCommandPalette();
    await user.click(await screen.findByRole("option", { name: "New conversation" }));
    expect(push).toHaveBeenCalledWith("/ask");
  });

  it("offers no owner-only or developer destinations", async () => {
    workspace.value = { status: "ready", workspace: { id: WS, role: "owner" } };
    renderPalette();
    openCommandPalette();
    await screen.findByRole("dialog");
    expect(screen.queryByRole("option", { name: /Responsible AI/ })).toBeNull();
  });

  it("searches content after a debounce and opens the block deep link with Enter", async () => {
    workspace.value = { status: "ready", workspace: { id: WS, role: "editor" } };
    searchWorkspace.mockResolvedValue(response());
    const user = userEvent.setup();
    renderPalette();
    openCommandPalette();
    const input = await screen.findByRole("combobox");
    await user.type(input, "a");
    expect(searchWorkspace).not.toHaveBeenCalled();
    await user.type(input, "tlas");

    const result = await screen.findByTestId("palette-search-result");
    expect(searchWorkspace).toHaveBeenCalledTimes(1);
    expect(searchWorkspace).toHaveBeenCalledWith(
      WS,
      { query: "atlas", mode: "hybrid", topK: 8 },
      expect.anything(),
    );
    expect(result).toHaveTextContent("Project Atlas");
    expect(result).toHaveTextContent("Plan › Launch");
    expect(within(result).getByText("Atlas", { selector: "mark" })).toBeInTheDocument();

    // Actions for the typed text are offered too.
    expect(screen.getByRole("option", { name: "Ask “atlas”" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Delegate/ })).toBeNull();

    // The first option (the search result) is active; Enter opens its citation route.
    await waitFor(() => expect(input).toHaveAttribute("aria-activedescendant", result.id));
    expect(result).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{Enter}");
    expect(push).toHaveBeenCalledWith(`/pages/${PAGE}?workspace=${WS}&block=${BLOCK}`);
  });

  it("moves through options with the arrow keys", async () => {
    workspace.value = { status: "ready", workspace: { id: WS, role: "editor" } };
    searchWorkspace.mockResolvedValue(response());
    const user = userEvent.setup();
    renderPalette();
    openCommandPalette();
    const input = await screen.findByRole("combobox");
    await user.type(input, "atlas");
    await screen.findByTestId("palette-search-result");
    await user.keyboard("{ArrowDown}{Enter}");
    expect(push).toHaveBeenCalledWith("/ask?q=atlas");
  });

  it("says nothing about search internals when meaning-based search is unavailable", async () => {
    workspace.value = { status: "ready", workspace: { id: WS, role: "viewer" } };
    searchWorkspace.mockResolvedValue(response({ semantic_available: false }));
    const user = userEvent.setup();
    renderPalette();
    openCommandPalette();
    await user.type(await screen.findByRole("combobox"), "atlas");
    await screen.findByTestId("palette-search-result");
    expect(screen.getByTestId("palette-search-status")).not.toHaveTextContent(
      /keyword|meaning|semantic/i,
    );
    // Viewers cannot create pages.
    expect(screen.queryByRole("option", { name: "New page" })).toBeNull();
  });

  it("shows no matches and a retry option on network failure", async () => {
    workspace.value = { status: "ready", workspace: { id: WS, role: "editor" } };
    searchWorkspace.mockResolvedValueOnce({ ...response(), results: [] });
    const user = userEvent.setup();
    renderPalette();
    openCommandPalette();
    const input = await screen.findByRole("combobox");
    await user.type(input, "zebra");
    await waitFor(() =>
      expect(screen.getByTestId("palette-search-status")).toHaveTextContent(
        "No matches in your pages for “zebra”",
      ),
    );

    searchWorkspace.mockRejectedValueOnce(new ApiError("offline", "network"));
    await user.clear(input);
    await user.type(input, "atlas");
    await waitFor(() =>
      expect(screen.getByTestId("palette-search-status")).toHaveTextContent(
        "Couldn't reach Devasya",
      ),
    );
    searchWorkspace.mockResolvedValueOnce(response());
    await user.click(screen.getByRole("option", { name: "Retry search" }));
    expect(await screen.findByTestId("palette-search-result")).toBeInTheDocument();
  });

  it("creates a new page and opens it", async () => {
    workspace.value = { status: "ready", workspace: { id: WS, role: "editor" } };
    createPage.mockResolvedValue({ id: PAGE });
    const user = userEvent.setup();
    renderPalette();
    openCommandPalette();
    await user.click(await screen.findByRole("option", { name: "New page" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/pages/${PAGE}`));
    expect(createPage).toHaveBeenCalledWith(WS, { title: "", parent_page_id: null });
  });

  it("matches page titles from the cached page tree", async () => {
    workspace.value = { status: "ready", workspace: { id: WS, role: "editor" } };
    searchWorkspace.mockResolvedValue({ ...response(), results: [] });
    const client = new QueryClient();
    client.setQueryData(
      ["user", "u1", "workspace", WS, "pages", "tree", "root"],
      [{ id: PAGE, title: "Roadmap 2025" }],
    );
    const user = userEvent.setup();
    renderPalette(client);
    openCommandPalette();
    await user.type(await screen.findByRole("combobox"), "road");
    await user.click(await screen.findByRole("option", { name: "Roadmap 2025" }));
    expect(push).toHaveBeenCalledWith(`/pages/${PAGE}`);
  });
});

describe("palette helpers", () => {
  it("matches every word against label and keywords", () => {
    expect(matchesCommand("go rev", "Go to Review")).toBe(true);
    expect(matchesCommand("appro", "Review", ["approve"])).toBe(true);
    expect(matchesCommand("xyz", "Review")).toBe(false);
  });

  it("splits text around matching words", () => {
    expect(highlightParts("The Atlas launch", "atlas LAUNCH")).toEqual([
      { text: "The ", match: false },
      { text: "Atlas", match: true },
      { text: " ", match: false },
      { text: "launch", match: true },
    ]);
    expect(highlightParts("abc", "a")).toEqual([{ text: "abc", match: false }]);
  });
});
