import { describe, expect, it } from "vitest";

import { isPublicPath, signInUrlPath } from "./route-access";

describe("isPublicPath", () => {
  it("allows only sign-in, auth handlers and the invite page", () => {
    expect(isPublicPath("/sign-in")).toBe(true);
    expect(isPublicPath("/auth/callback")).toBe(true);
    expect(isPublicPath("/auth/sign-out")).toBe(true);
    expect(isPublicPath("/invite")).toBe(true);
    for (const path of [
      "/",
      "/inbox",
      "/pages",
      "/pages/abc",
      "/sign-in-evil",
      "/authx",
      "/invite/x",
    ]) {
      expect(isPublicPath(path)).toBe(false);
    }
  });
});

describe("signInUrlPath", () => {
  it("encodes next and notice", () => {
    expect(signInUrlPath("/pages/a?b=1")).toBe("/sign-in?next=%2Fpages%2Fa%3Fb%3D1");
    expect(signInUrlPath("/", "session-expired")).toBe("/sign-in?notice=session-expired");
    expect(signInUrlPath(null)).toBe("/sign-in");
  });
});
