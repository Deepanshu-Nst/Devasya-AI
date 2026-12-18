import { describe, expect, it } from "vitest";

import { isNavItemActive, NAV_ITEMS } from "./nav-config";

describe("NAV_ITEMS", () => {
  it("lists the seven workspace routes in order", () => {
    expect(NAV_ITEMS.map((item) => item.href)).toEqual([
      "/inbox",
      "/pages",
      "/databases",
      "/search",
      "/graph",
      "/brief",
      "/settings",
    ]);
  });

  it("has unique ids and non-empty labels", () => {
    expect(new Set(NAV_ITEMS.map((item) => item.id)).size).toBe(NAV_ITEMS.length);
    for (const item of NAV_ITEMS) expect(item.label).not.toBe("");
  });
});

describe("isNavItemActive", () => {
  const pages = NAV_ITEMS.find((item) => item.id === "pages")!;

  it("matches the route and its children only", () => {
    expect(isNavItemActive(pages, "/pages")).toBe(true);
    expect(isNavItemActive(pages, "/pages/abc")).toBe(true);
    expect(isNavItemActive(pages, "/pages-other")).toBe(false);
    expect(isNavItemActive(pages, "/inbox")).toBe(false);
  });
});
