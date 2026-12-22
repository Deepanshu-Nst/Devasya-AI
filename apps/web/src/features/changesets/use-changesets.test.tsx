import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  approveChangeset: vi.fn(),
  rejectChangeset: vi.fn(),
  undoChangeset: vi.fn(),
  getChangeset: vi.fn(),
  listChangesets: vi.fn(),
}));

vi.mock("@/lib/api/changesets", () => api);
vi.mock("../workspace/use-workspace", () => ({
  useWorkspaceScope: () => ({ userId: "u1", workspaceId: "w1", role: "editor" }),
}));

import { useDecideChangeset } from "./use-changesets";

const PREFIX = ["user", "u1", "workspace", "w1"];
const EXPECTED_KEYS = [
  [...PREFIX, "changesets"], // detail, pending badge, Review list
  [...PREFIX, "agent-runs"], // run list and the run detail of this changeset
  [...PREFIX, "pages"], // tree, recent pages, page details (titles)
  [...PREFIX, "search"], // search page and palette results
];

function setup() {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => useDecideChangeset("cs1"), { wrapper });
  return { client, invalidate, result };
}

function invalidatedKeys(spy: { mock: { calls: unknown[][] } }) {
  return spy.mock.calls.map((call) => (call[0] as { queryKey: unknown[] }).queryKey);
}

beforeEach(() => vi.clearAllMocks());

describe("useDecideChangeset", () => {
  it.each(["approve", "reject"] as const)("re-reads every affected list after %s", async (d) => {
    api.approveChangeset.mockResolvedValue({ id: "cs1", status: "applied" });
    api.rejectChangeset.mockResolvedValue({ id: "cs1", status: "rejected" });
    const { client, invalidate, result } = setup();
    await act(() => result.current.mutateAsync(d));
    expect(invalidatedKeys(invalidate)).toEqual(expect.arrayContaining(EXPECTED_KEYS));
    expect(client.getQueryData([...PREFIX, "changesets", "detail", "cs1"])).toMatchObject({
      id: "cs1",
    });
  });

  it("re-reads every affected list after undo and caches the revert", async () => {
    api.undoChangeset.mockResolvedValue({
      original: { id: "cs1", status: "reverted" },
      revert: { id: "cs2", status: "applied" },
    });
    const { client, invalidate, result } = setup();
    await act(() => result.current.mutateAsync("undo"));
    expect(invalidatedKeys(invalidate)).toEqual(expect.arrayContaining(EXPECTED_KEYS));
    expect(client.getQueryData([...PREFIX, "changesets", "detail", "cs2"])).toMatchObject({
      id: "cs2",
    });
  });

  it("re-reads from the server even when the decision fails", async () => {
    api.approveChangeset.mockRejectedValue(new Error("conflict"));
    const { invalidate, result } = setup();
    await act(async () => {
      await result.current.mutateAsync("approve").catch(() => undefined);
    });
    expect(invalidatedKeys(invalidate)).toEqual(expect.arrayContaining(EXPECTED_KEYS));
  });

  it("refreshes the open page title and the pending badge (prefix match)", async () => {
    api.approveChangeset.mockResolvedValue({ id: "cs1", status: "applied" });
    const { client, result } = setup();
    const pageKey = [...PREFIX, "pages", "detail", "p1"];
    const badgeKey = [...PREFIX, "changesets", "list", "awaiting_approval"];
    const treeKey = [...PREFIX, "pages", "tree", "root"];
    const recentKey = [...PREFIX, "pages", "recent", "all", 20];
    for (const key of [pageKey, badgeKey, treeKey, recentKey]) client.setQueryData(key, {});
    await act(() => result.current.mutateAsync("approve"));
    for (const key of [pageKey, badgeKey, treeKey, recentKey]) {
      expect(client.getQueryState(key)?.isInvalidated).toBe(true);
    }
  });
});
