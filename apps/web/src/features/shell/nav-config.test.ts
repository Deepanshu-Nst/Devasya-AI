import { describe, expect, it } from "vitest";

import {
  activeConversationIdFromPath,
  countLabel,
  isNavItemActive,
  NAV_ITEMS,
  PRIMARY_NAV_ITEMS,
  REVIEW_NAV_ITEM,
  SETTINGS_NAV_ITEM,
} from "./nav-config";

describe("nav config", () => {
  it("lists Home, Conversations, Pages and Search, in order", () => {
    expect(PRIMARY_NAV_ITEMS.map((item) => [item.label, item.href])).toEqual([
      ["Home", "/ask"],
      ["Conversations", "/conversations"],
      ["Pages", "/pages"],
      ["Search", "/search"],
    ]);
  });

  it("keeps Review separate (shown only with a badge) and pins Settings last", () => {
    expect(REVIEW_NAV_ITEM.href).toBe("/review");
    expect(PRIMARY_NAV_ITEMS).not.toContain(REVIEW_NAV_ITEM);
    expect(NAV_ITEMS.at(-1)).toBe(SETTINGS_NAV_ITEM);
  });

  it("drops merged, hidden and unfinished sections", () => {
    const labels = NAV_ITEMS.map((item) => item.label);
    for (const hidden of [
      "Capture",
      "Ask",
      "Agents",
      "Knowledge graph",
      "Talk",
      "Databases",
      "Daily Brief",
      "Responsible AI",
      "Inbox",
      "Delegate",
    ]) {
      expect(labels).not.toContain(hidden);
    }
  });

  it("has unique ids and no internal language", () => {
    expect(new Set(NAV_ITEMS.map((item) => item.id)).size).toBe(NAV_ITEMS.length);
    for (const item of NAV_ITEMS) {
      expect(item.label).not.toBe("");
      expect(`${item.label} ${item.description}`).not.toMatch(
        /\bM[1-9]\b|Coming in|Planned|agent|MCP|workflow/i,
      );
    }
  });
});

describe("isNavItemActive", () => {
  const home = PRIMARY_NAV_ITEMS.find((item) => item.id === "home")!;
  const pages = PRIMARY_NAV_ITEMS.find((item) => item.id === "pages")!;

  it("matches the route and its children only", () => {
    expect(isNavItemActive(pages, "/pages")).toBe(true);
    expect(isNavItemActive(pages, "/pages/abc")).toBe(true);
    expect(isNavItemActive(pages, "/pages-other")).toBe(false);
    expect(isNavItemActive(pages, "/search")).toBe(false);
    expect(isNavItemActive(pages, null)).toBe(false);
  });

  it("marks Home active on the chat and on a conversation", () => {
    expect(isNavItemActive(home, "/ask")).toBe(true);
    expect(isNavItemActive(home, "/ask/3f2b8a10-1111-4222-8333-444455556666")).toBe(true);
    expect(isNavItemActive(home, "/conversations")).toBe(false);
  });
});

describe("activeConversationIdFromPath", () => {
  it("extracts the id from /ask/<id> only", () => {
    expect(activeConversationIdFromPath("/ask/abc-123")).toBe("abc-123");
    expect(activeConversationIdFromPath("/ask/abc-123/")).toBe("abc-123");
    for (const path of ["/ask", "/conversations", "/ask/a/b", null]) {
      expect(activeConversationIdFromPath(path)).toBeNull();
    }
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
