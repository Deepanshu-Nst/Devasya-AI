import { describe, expect, it } from "vitest";

import { activePageIdFromPath } from "./active-page";

describe("activePageIdFromPath", () => {
  it("extracts the page id from /pages/<uuid>", () => {
    expect(activePageIdFromPath("/pages/3F2B8A10-1111-4222-8333-444455556666")).toBe(
      "3f2b8a10-1111-4222-8333-444455556666",
    );
  });
  it("is null elsewhere", () => {
    for (const path of ["/pages", "/inbox", "/pages/not-a-uuid", "/pages/x/y", null]) {
      expect(activePageIdFromPath(path)).toBeNull();
    }
  });
});
