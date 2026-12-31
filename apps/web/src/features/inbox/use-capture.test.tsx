import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

const createCapture = vi.hoisted(() => vi.fn());
const uploadCaptureFile = vi.hoisted(() => vi.fn());

vi.mock("@/lib/api/captures", () => ({ createCapture, uploadCaptureFile }));
vi.mock("../workspace/use-workspace", () => ({
  useWorkspaceScope: () => ({ userId: "u1", workspaceId: "w1", role: "editor" }),
}));

import { useCapture, useUploadCapture } from "./use-capture";

describe("useCapture", () => {
  it("re-reads the page tree, recent pages and search after a capture", async () => {
    createCapture.mockResolvedValue({ page: { id: "p1" } });
    const client = new QueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const tree = ["user", "u1", "workspace", "w1", "pages", "tree", "root"];
    const recent = ["user", "u1", "workspace", "w1", "pages", "recent", "all", 20];
    const search = ["user", "u1", "workspace", "w1", "search", "hybrid", "atlas"];
    for (const key of [tree, recent, search]) client.setQueryData(key, {});

    const { result } = renderHook(() => useCapture(), { wrapper });
    await act(() => result.current.mutateAsync({ text: "Atlas notes" } as never));

    expect(invalidate.mock.calls.map((call) => call[0]?.queryKey)).toEqual(
      expect.arrayContaining([
        ["user", "u1", "workspace", "w1", "pages"],
        ["user", "u1", "workspace", "w1", "search"],
      ]),
    );
    for (const key of [tree, recent, search]) {
      expect(client.getQueryState(key)?.isInvalidated).toBe(true);
    }
  });

  it("uploads a document to the current workspace and re-reads pages and search", async () => {
    uploadCaptureFile.mockResolvedValue({ page_id: "p2" });
    const client = new QueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const file = new File(["%PDF-1.4"], "report.pdf", { type: "application/pdf" });
    const { result } = renderHook(() => useUploadCapture(), { wrapper });
    await act(() => result.current.mutateAsync(file));

    expect(uploadCaptureFile).toHaveBeenCalledWith("w1", file);
    expect(invalidate.mock.calls.map((call) => call[0]?.queryKey)).toEqual(
      expect.arrayContaining([
        ["user", "u1", "workspace", "w1", "pages"],
        ["user", "u1", "workspace", "w1", "search"],
      ]),
    );
  });
});
