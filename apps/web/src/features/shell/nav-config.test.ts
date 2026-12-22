import { describe, expect, it } from "vitest";

import { isNavItemActive, NAV_ITEMS, navItemsForRole } from "./nav-config";

describe("NAV_ITEMS", () => {
  it("lists the ten workspace routes in order", () => {
    expect(NAV_ITEMS.map((item) => item.href)).toEqual([
      "/inbox",
      "/pages",
      "/databases",
      "/ask",
      "/delegate",
      "/talk",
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

describe("navItemsForRole", () => {
  it("adds Responsible AI for owners only, before Settings", () => {
    const owner = navItemsForRole("owner").map((item) => item.href);
    expect(owner).toContain("/responsible-ai");
    expect(owner.at(-1)).toBe("/settings");
    expect(owner.indexOf("/responsible-ai")).toBe(owner.length - 2);
    for (const role of ["editor", "viewer", null] as const) {
      expect(navItemsForRole(role).map((item) => item.href)).not.toContain("/responsible-ai");
    }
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
