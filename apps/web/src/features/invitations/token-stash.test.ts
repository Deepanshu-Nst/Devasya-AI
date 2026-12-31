import { beforeEach, describe, expect, it } from "vitest";

import { clearStashedToken, readStashedToken, stashToken, tokenFromHash } from "./token-stash";

describe("tokenFromHash", () => {
  it("reads the token from the fragment", () => {
    expect(tokenFromHash("#token=abc_DEF-1")).toBe("abc_DEF-1");
    expect(tokenFromHash("token=abc")).toBe("abc");
  });
  it("rejects missing, empty and oversized tokens", () => {
    expect(tokenFromHash("")).toBeNull();
    expect(tokenFromHash("#")).toBeNull();
    expect(tokenFromHash("#token=")).toBeNull();
    expect(tokenFromHash("#other=1")).toBeNull();
    expect(tokenFromHash(`#token=${"a".repeat(513)}`)).toBeNull();
  });
});

describe("token stash", () => {
  beforeEach(() => window.sessionStorage.clear());

  it("stores, reads and clears", () => {
    stashToken("t1", window.sessionStorage);
    expect(readStashedToken(window.sessionStorage)).toBe("t1");
    clearStashedToken(window.sessionStorage);
    expect(readStashedToken(window.sessionStorage)).toBeNull();
  });

  it("survives unavailable storage", () => {
    const broken = {
      getItem: () => {
        throw new Error("denied");
      },
      setItem: () => {
        throw new Error("denied");
      },
      removeItem: () => {
        throw new Error("denied");
      },
    } as unknown as Storage;
    expect(readStashedToken(undefined)).toBeNull();
    expect(readStashedToken(broken)).toBeNull();
    expect(() => stashToken("t", broken)).not.toThrow();
    expect(() => clearStashedToken(broken)).not.toThrow();
  });
});
