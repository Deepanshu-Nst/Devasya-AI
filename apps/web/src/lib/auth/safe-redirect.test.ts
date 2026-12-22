import { describe, expect, it } from "vitest";

import { DEFAULT_NEXT_PATH, safeNextPath } from "./safe-redirect";

describe("safeNextPath", () => {
  it.each([
    ["/pages", "/pages"],
    ["/pages/3f2b?tab=1#top", "/pages/3f2b?tab=1#top"],
    ["/search?q=100%25", "/search?q=100%25"],
    ["/pages/a%20b", "/pages/a%20b"],
  ])("accepts %s", (input, expected) => {
    expect(safeNextPath(input)).toBe(expected);
  });

  it.each([
    "//evil.example",
    "///evil.example",
    "/\\evil.example",
    "\\\\evil.example",
    "\\/evil.example",
    "https://evil.example",
    "javascript:alert(1)",
    "evil.example",
    "pages",
    "",
    "/%2f%2fevil.example",
    "/%2F/evil.example",
    "/%5Cevil.example",
    "/%255c%255cevil.example",
    "/%252f%252fevil.example",
    "/\t/evil.example",
    "/%09/evil.example",
    "/%0d%0aSet-Cookie:x=1",
    "/\u0000",
    "/sign-in",
    "/auth/callback?code=1",
    `/${"a".repeat(3000)}`,
  ])("rejects %j", (input) => {
    expect(safeNextPath(input)).toBe(DEFAULT_NEXT_PATH);
  });

  it("handles null, undefined and a custom fallback", () => {
    expect(safeNextPath(null)).toBe("/inbox");
    expect(safeNextPath(undefined, "/pages")).toBe("/pages");
    expect(safeNextPath("//x", "/pages")).toBe("/pages");
  });

  it("rejects deeply nested encodings", () => {
    let value = "/evil.example";
    for (let i = 0; i < 7; i += 1) value = encodeURIComponent(value);
    expect(safeNextPath(`/${value}`)).toBe(DEFAULT_NEXT_PATH);
  });
});
