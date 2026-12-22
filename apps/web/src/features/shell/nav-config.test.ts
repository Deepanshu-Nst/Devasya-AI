import { describe, expect, it } from "vitest";

import {
  countLabel,
  isNavItemActive,
  NAV_ITEMS,
  PRIMARY_NAV_ITEMS,
  SECONDARY_NAV_ITEMS,
  SETTINGS_NAV_ITEM,
} from "./nav-config";

describe("nav config", () => {
  it("lists the core loop first, in order", () => {
    expect(PRIMARY_NAV_ITEMS.map((item) => [item.label, item.href])).toEqual([
      ["Home", "/home"],
      ["Capture", "/inbox"],
      ["Pages", "/pages"],
      ["Ask", "/ask"],
      ["Agents", "/delegate"],
      ["Review", "/review"],
    ]);
  });

  it("keeps Search (palette action), Knowledge graph and Talk secondary", () => {
    expect(SECONDARY_NAV_ITEMS.map((item) => item.label)).toEqual([
      "Search",
      "Knowledge graph",
      "Talk",
    ]);
    const search = SECONDARY_NAV_ITEMS[0]!;
    expect(search.kind).toBe("action");
    expect(search.kind === "action" && search.action).toBe("open-palette");
  });

  it("pins Settings last and drops unbuilt and admin-only entries", () => {
    expect(NAV_ITEMS.at(-1)).toBe(SETTINGS_NAV_ITEM);
    const labels = NAV_ITEMS.map((item) => item.label);
    for (const hidden of ["Databases", "Daily Brief", "Responsible AI", "Inbox", "Delegate"]) {
      expect(labels).not.toContain(hidden);
    }
  });

  it("has unique ids and no internal milestone language", () => {
    expect(new Set(NAV_ITEMS.map((item) => item.id)).size).toBe(NAV_ITEMS.length);
    for (const item of NAV_ITEMS) {
      expect(item.label).not.toBe("");
      expect(`${item.label} ${item.description}`).not.toMatch(/\bM[1-9]\b|Coming in|Planned for/);
    }
  });
});

describe("isNavItemActive", () => {
  const pages = PRIMARY_NAV_ITEMS.find((item) => item.id === "pages")!;

  it("matches the route and its children only", () => {
    expect(isNavItemActive(pages, "/pages")).toBe(true);
    expect(isNavItemActive(pages, "/pages/abc")).toBe(true);
    expect(isNavItemActive(pages, "/pages-other")).toBe(false);
    expect(isNavItemActive(pages, "/inbox")).toBe(false);
  });

  it("is never active for actions", () => {
    expect(isNavItemActive(SECONDARY_NAV_ITEMS[0]!, "/search")).toBe(false);
  });
});

describe("countLabel", () => {
  it("hides zero and caps at 9+", () => {
    expect(countLabel(0)).toBeNull();
    expect(countLabel(3)).toBe("3");
    expect(countLabel(12)).toBe("9+");
    expect(countLabel(2, true)).toBe("9+");
  });
});
