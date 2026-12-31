import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import { queryKeys } from "../query-keys";
import { createSessionGuard } from "./session-guard";

function setup(initialUserId = "user-a") {
  const queryClient = new QueryClient();
  queryClient.setQueryData(queryKeys.bootstrap(initialUserId), { secret: "a-data" });
  const clearOfflineDocuments = vi.fn(async () => undefined);
  const onSignedOut = vi.fn();
  const onUserChanged = vi.fn();
  const guard = createSessionGuard({
    queryClient,
    clearOfflineDocuments,
    initialUserId,
    onSignedOut,
    onUserChanged,
  });
  return { queryClient, clearOfflineDocuments, onSignedOut, onUserChanged, guard };
}

describe("query keys", () => {
  it("always start with ['user', userId]", () => {
    const keys = [
      queryKeys.bootstrap("u"),
      queryKeys.workspace("u", "w"),
      queryKeys.pages("u", "w"),
      queryKeys.pageTrees("u", "w"),
      queryKeys.pageTree("u", "w", null),
      queryKeys.pageTree("u", "w", "p"),
      queryKeys.pageDetail("u", "w", "p"),
    ];
    for (const key of keys) expect(key.slice(0, 2)).toEqual(["user", "u"]);
    expect(queryKeys.pageTree("u", "w", null).at(-1)).toBe("root");
  });

  it("scopes by workspace so another workspace never shares cache entries", () => {
    expect(queryKeys.pageTree("u", "w1", null)).not.toEqual(queryKeys.pageTree("u", "w2", null));
  });
});

describe("session guard", () => {
  it("clears the query cache and offline documents on sign-out", async () => {
    const { guard, queryClient, clearOfflineDocuments, onSignedOut } = setup();
    await guard.handle("SIGNED_OUT", null);
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
    expect(clearOfflineDocuments).toHaveBeenCalledTimes(1);
    expect(onSignedOut).toHaveBeenCalledTimes(1);
  });

  it("clears everything when the signed-in user id changes", async () => {
    const { guard, queryClient, clearOfflineDocuments, onUserChanged, onSignedOut } = setup();
    await guard.handle("SIGNED_IN", "user-b");
    expect(queryClient.getQueryData(queryKeys.bootstrap("user-a"))).toBeUndefined();
    expect(clearOfflineDocuments).toHaveBeenCalledTimes(1);
    expect(onUserChanged).toHaveBeenCalledTimes(1);
    expect(onSignedOut).not.toHaveBeenCalled();
  });

  it("keeps the cache for token refreshes and repeated events of the same user", async () => {
    const { guard, queryClient, clearOfflineDocuments } = setup();
    await guard.handle("TOKEN_REFRESHED", "user-a");
    await guard.handle("SIGNED_IN", "user-a");
    await guard.handle("INITIAL_SESSION", null);
    expect(queryClient.getQueryData(queryKeys.bootstrap("user-a"))).toEqual({ secret: "a-data" });
    expect(clearOfflineDocuments).not.toHaveBeenCalled();
  });

  it("still clears the query cache and signs out when the offline cache fails to clear", async () => {
    const { guard, queryClient, clearOfflineDocuments, onSignedOut } = setup();
    clearOfflineDocuments.mockRejectedValueOnce(new Error("idb blocked"));
    await guard.handle("SIGNED_OUT", null);
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
    expect(onSignedOut).toHaveBeenCalled();
  });

  it("clears local data for an explicit sign-out from this tab", async () => {
    const { guard, queryClient, clearOfflineDocuments } = setup();
    await guard.signOutLocalState();
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
    expect(clearOfflineDocuments).toHaveBeenCalledTimes(1);
  });
});
