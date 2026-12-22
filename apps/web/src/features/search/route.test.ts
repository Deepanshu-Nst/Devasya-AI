import { describe, expect, it } from "vitest";

import { pageRoute } from "./route";

describe("pageRoute", () => {
  it("accepts in-app page routes only", () => {
    expect(pageRoute("/pages/abc?workspace=w&block=b")).toBe("/pages/abc?workspace=w&block=b");
    expect(pageRoute("https://evil.test/pages/a")).toBeNull();
    expect(pageRoute("//evil.test")).toBeNull();
    expect(pageRoute("/settings")).toBeNull();
  });
});
