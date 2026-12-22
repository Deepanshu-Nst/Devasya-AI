import { describe, expect, it } from "vitest";

import { initialsOf, userFromClaims } from "./claims";

const base = { sub: "11111111-1111-4111-8111-111111111111", role: "authenticated" };

describe("userFromClaims", () => {
  it("maps verified claims to display data", () => {
    expect(
      userFromClaims({
        ...base,
        email: "ada@example.test",
        user_metadata: {
          full_name: "Ada Lovelace",
          picture: "https://lh3.googleusercontent.com/a",
        },
      }),
    ).toEqual({
      id: base.sub,
      email: "ada@example.test",
      displayName: "Ada Lovelace",
      avatarUrl: "https://lh3.googleusercontent.com/a",
    });
  });

  it("drops non-https avatar URLs and invents nothing", () => {
    const user = userFromClaims({ ...base, user_metadata: { avatar_url: "javascript:alert(1)" } });
    expect(user).toEqual({ id: base.sub, email: null, displayName: null, avatarUrl: null });
  });

  it("rejects anonymous, non-authenticated and malformed claims", () => {
    expect(userFromClaims({ ...base, is_anonymous: true })).toBeNull();
    expect(userFromClaims({ ...base, role: "anon" })).toBeNull();
    expect(userFromClaims({ role: "authenticated" })).toBeNull();
    expect(userFromClaims(null)).toBeNull();
  });
});

describe("initialsOf", () => {
  it("uses two name parts, then email, then a placeholder", () => {
    expect(initialsOf("Ada Lovelace", null)).toBe("AL");
    expect(initialsOf("ada", null)).toBe("A");
    expect(initialsOf(null, "ben.tester@example.test")).toBe("BT");
    expect(initialsOf(null, null)).toBe("?");
  });
});
