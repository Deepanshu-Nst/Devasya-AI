import { describe, expect, it } from "vitest";

import { isSameOriginRequest } from "./same-origin";

const allowed = ["http://localhost:3000"];

describe("isSameOriginRequest", () => {
  it("accepts a matching Origin", () => {
    expect(isSameOriginRequest(new Headers({ origin: "http://localhost:3000" }), allowed)).toBe(
      true,
    );
  });
  it("rejects a foreign or null Origin even when Sec-Fetch-Site claims same-origin", () => {
    expect(
      isSameOriginRequest(
        new Headers({ origin: "https://evil.example", "sec-fetch-site": "same-origin" }),
        allowed,
      ),
    ).toBe(false);
    expect(isSameOriginRequest(new Headers({ origin: "null" }), allowed)).toBe(false);
  });
  it("falls back to Sec-Fetch-Site when Origin is absent", () => {
    expect(isSameOriginRequest(new Headers({ "sec-fetch-site": "same-origin" }), allowed)).toBe(
      true,
    );
    expect(isSameOriginRequest(new Headers({ "sec-fetch-site": "cross-site" }), allowed)).toBe(
      false,
    );
  });
  it("rejects when neither header is present", () => {
    expect(isSameOriginRequest(new Headers(), allowed)).toBe(false);
  });
});
