import { describe, expect, it } from "vitest";

import type { Citation } from "@/lib/api/ask-schemas";

import { citationHref } from "./citation-link";

const base: Citation = {
  ref: "S1",
  ordinal: 1,
  page_id: "11111111-1111-1111-1111-111111111111",
  block_id: null,
  source_block_id: "b1",
  source_revision: 1,
  page_title: "T",
  heading_path: [],
  excerpt: "",
  route: "/pages/11111111-1111-1111-1111-111111111111?workspace=w&block=b1",
  available: true,
};

describe("citationHref", () => {
  it("appends the conversation for the way back", () => {
    expect(citationHref(base, "c1")).toBe(`${base.route}&conversation=c1`);
    expect(citationHref(base, null)).toBe(base.route);
  });

  it("refuses unavailable citations and routes outside /pages", () => {
    expect(citationHref({ ...base, available: false }, "c1")).toBeNull();
    expect(citationHref({ ...base, route: "https://evil.test/pages/x" }, "c1")).toBeNull();
    expect(citationHref({ ...base, route: "//evil.test" }, "c1")).toBeNull();
    expect(citationHref({ ...base, route: "/settings" }, "c1")).toBeNull();
  });
});
