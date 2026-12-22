import { describe, expect, it } from "vitest";

import { routeTask } from "./route-task";

describe("routeTask", () => {
  it("uses the single agent for one edit", () => {
    expect(routeTask("Add a follow-up task to the Atlas page").workflow).toBe("delegate");
    expect(routeTask("Rename the roadmap page to Q3 roadmap").workflow).toBe("delegate");
  });

  it("uses research for findings without edits", () => {
    expect(routeTask("What do we know about the Atlas launch?").workflow).toBe("research");
    expect(routeTask("Research our pricing decisions").workflow).toBe("research");
  });

  it("does not use research when the task also asks for an edit", () => {
    expect(routeTask("Research pricing and add a summary to the roadmap").workflow).toBe(
      "delegate",
    );
  });

  it("uses the supervisor for multi-part tasks", () => {
    expect(routeTask("- Summarize the meeting\n- Add tasks to the roadmap").workflow).toBe(
      "complex",
    );
    expect(routeTask("Summarize the notes and then add tasks to the board").workflow).toBe(
      "complex",
    );
  });

  it("only uses maintenance when explicitly asked for a page", () => {
    expect(routeTask("Keep this up to date").workflow).toBe("delegate");
    expect(routeTask("anything", { pageId: "p1", intent: "maintain" }).workflow).toBe(
      "maintenance",
    );
    expect(routeTask("anything", { pageId: "p1" }).workflow).toBe("delegate");
  });

  it("always explains the choice", () => {
    expect(routeTask("x").explanation).toMatch(/^Devasya will/);
  });
});
