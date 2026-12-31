import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../workspace/use-workspace", () => ({
  useWorkspaceScope: () => ({ userId: "u", workspaceId: "w", role: "editor" }),
}));

const stream = vi.hoisted(() => ({ events: [] as unknown[] }));
vi.mock("@/lib/api/ask", () => ({
  streamAsk: async function* () {
    for (const event of stream.events) yield event;
  },
}));

import { useAskController } from "./use-ask-controller";
import { TITLE_REFRESH_DELAYS_MS, useTitleRefresh } from "./use-title-refresh";

const C1 = "11111111-1111-4111-8111-111111111111";
const LIST = JSON.stringify(["user", "u", "workspace", "w", "conversations", "list"]);
const DETAIL = JSON.stringify(["user", "u", "workspace", "w", "conversations", "detail", C1]);

function client() {
  const queryClient = new QueryClient();
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  const keys = () => invalidate.mock.calls.map((call) => JSON.stringify(call[0]?.queryKey));
  return { wrapper, invalidate, keys };
}

const MESSAGE = {
  id: "33333333-3333-4333-8333-333333333333",
  role: "assistant",
  content: "Hello!",
  status: "completed",
  error_code: null,
  created_at: "2026-01-01T00:00:00Z",
  completed_at: "2026-01-01T00:00:01Z",
  citations: [],
  metadata: {},
};

beforeEach(() => {
  vi.useFakeTimers();
  stream.events = [
    {
      type: "conversation",
      data: {
        conversation_id: C1,
        user_message_id: "22222222-2222-4222-8222-222222222222",
        assistant_message_id: MESSAGE.id,
      },
    },
    { type: "done", data: { message: MESSAGE } },
  ];
});

afterEach(() => {
  vi.useRealTimers();
});

describe("useTitleRefresh", () => {
  it("re-reads the list and the conversation after each delay", () => {
    const { wrapper, invalidate, keys } = client();
    const { result } = renderHook(() => useTitleRefresh(), { wrapper });
    act(() => result.current(C1));
    expect(invalidate).not.toHaveBeenCalled();

    act(() => vi.advanceTimersByTime(TITLE_REFRESH_DELAYS_MS[0]));
    expect(keys()).toEqual([LIST, DETAIL]);
    act(() => vi.advanceTimersByTime(TITLE_REFRESH_DELAYS_MS[1]));
    expect(keys()).toEqual([LIST, DETAIL, LIST, DETAIL]);
  });

  it("drops pending refreshes on unmount", () => {
    const { wrapper, invalidate } = client();
    const { result, unmount } = renderHook(() => useTitleRefresh(), { wrapper });
    act(() => result.current(C1));
    unmount();
    act(() => vi.advanceTimersByTime(10_000));
    expect(invalidate).not.toHaveBeenCalled();
  });
});

describe("useAskController title refresh", () => {
  async function send(conversationId: string | null) {
    const { wrapper, invalidate, keys } = client();
    const { result } = renderHook(() => useAskController(() => undefined), { wrapper });
    await act(async () => result.current.send("hi", conversationId));
    invalidate.mockClear();
    act(() => vi.advanceTimersByTime(TITLE_REFRESH_DELAYS_MS[0]));
    return keys();
  }

  it("re-reads the new conversation once its first answer is done", async () => {
    expect(await send(null)).toEqual([LIST, DETAIL]);
  });

  it("does not schedule it for later turns or failed answers", async () => {
    expect(await send(C1)).toEqual([]);
    stream.events = [stream.events[0], { type: "error", data: { code: "x", message: "" } }];
    expect(await send(null)).toEqual([]);
  });
});
