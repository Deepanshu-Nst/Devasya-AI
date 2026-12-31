import { describe, expect, it } from "vitest";

import type { WorkspaceSummary } from "@/lib/api/schemas";

import {
  readSelectedWorkspaceId,
  resolveWorkspace,
  writeSelectedWorkspaceId,
} from "./selected-workspace";

const ws = (id: string): WorkspaceSummary => ({
  id,
  name: id,
  slug: id,
  is_personal: false,
  is_sample: false,
  role: "owner",
  created_at: "",
  updated_at: "",
});

describe("selected workspace", () => {
  it("prefers the stored workspace when it is still the user's, else the default", () => {
    const list = [ws("w1"), ws("w2")];
    expect(resolveWorkspace(list, "w1", "w2")?.id).toBe("w2");
    expect(resolveWorkspace(list, "w1", "gone")?.id).toBe("w1");
    expect(resolveWorkspace(list, "missing", null)?.id).toBe("w1");
    expect(resolveWorkspace([], "w1", null)).toBeNull();
  });

  it("stores the id per user", () => {
    window.localStorage.clear();
    writeSelectedWorkspaceId("u1", "w1", window.localStorage);
    expect(readSelectedWorkspaceId("u1", window.localStorage)).toBe("w1");
    expect(readSelectedWorkspaceId("u2", window.localStorage)).toBeNull();
  });

  it("survives unavailable storage", () => {
    expect(readSelectedWorkspaceId("u1", undefined)).toBeNull();
    const broken = {
      getItem: () => {
        throw new Error("denied");
      },
      setItem: () => {
        throw new Error("denied");
      },
    } as unknown as Storage;
    expect(readSelectedWorkspaceId("u1", broken)).toBeNull();
    expect(() => writeSelectedWorkspaceId("u1", "w", broken)).not.toThrow();
  });
});
