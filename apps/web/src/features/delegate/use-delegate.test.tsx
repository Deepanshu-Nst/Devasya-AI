import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

const agents = vi.hoisted(() => ({
  createAgentRun: vi.fn(),
  cancelAgentRun: vi.fn(),
  retryAgentRun: vi.fn(),
  getAgentRun: vi.fn(),
  listAgentRuns: vi.fn(),
  streamRunEvents: vi.fn(),
}));

vi.mock("@/lib/api/agents", () => agents);
vi.mock("../workspace/use-workspace", () => ({
  useWorkspaceScope: () => ({ userId: "u1", workspaceId: "w1", role: "editor" }),
}));

import { useCancelRun, useCreateRun } from "./use-delegate";

const RUNS = ["user", "u1", "workspace", "w1", "agent-runs"];

function wrap() {
  const client = new QueryClient();
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, invalidate, wrapper };
}

describe("run mutations", () => {
  it("useCreateRun re-reads the task list", async () => {
    agents.createAgentRun.mockResolvedValue({ run: { id: "r1" } });
    const { client, invalidate, wrapper } = wrap();
    const listKey = [...RUNS, "list"];
    client.setQueryData(listKey, {});
    const { result } = renderHook(() => useCreateRun(), { wrapper });
    await act(() => result.current.mutateAsync({ request: "Tidy the Roadmap page" } as never));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: RUNS });
    expect(client.getQueryState(listKey)?.isInvalidated).toBe(true);
  });

  it("useCancelRun re-reads the run list and detail", async () => {
    agents.cancelAgentRun.mockResolvedValue({});
    const { client, wrapper } = wrap();
    const detailKey = [...RUNS, "detail", "r1"];
    client.setQueryData(detailKey, {});
    const { result } = renderHook(() => useCancelRun(), { wrapper });
    await act(() => result.current.mutateAsync("r1"));
    expect(client.getQueryState(detailKey)?.isInvalidated).toBe(true);
  });
});
