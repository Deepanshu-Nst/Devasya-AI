import { describe, expect, it } from "vitest";

import { conversationGroupLabel, groupConversationsByDate } from "./conversation-groups";

// Local time, mid-afternoon, so day boundaries are unambiguous.
const now = new Date(2026, 5, 15, 15, 0, 0).getTime();
const at = (daysBack: number, hours = 10) =>
  new Date(2026, 5, 15 - daysBack, hours, 0, 0).toISOString();

describe("conversationGroupLabel", () => {
  it("buckets by local calendar day of the last activity", () => {
    expect(conversationGroupLabel({ updated_at: at(0, 0) }, now)).toBe("Today");
    expect(conversationGroupLabel({ updated_at: at(1, 23) }, now)).toBe("Yesterday");
    expect(conversationGroupLabel({ updated_at: at(2) }, now)).toBe("Previous 7 days");
    expect(conversationGroupLabel({ updated_at: at(7) }, now)).toBe("Previous 7 days");
    expect(conversationGroupLabel({ updated_at: at(8) }, now)).toBe("Previous 30 days");
    expect(conversationGroupLabel({ updated_at: at(30) }, now)).toBe("Previous 30 days");
    expect(conversationGroupLabel({ updated_at: at(31) }, now)).toBe("Older");
  });

  it("prefers updated_at, falls back to created_at, and files unusable dates as Older", () => {
    expect(conversationGroupLabel({ updated_at: at(0), created_at: at(40) }, now)).toBe("Today");
    expect(conversationGroupLabel({ created_at: at(1) }, now)).toBe("Yesterday");
    expect(conversationGroupLabel({ updated_at: "not a date" }, now)).toBe("Older");
    expect(conversationGroupLabel({}, now)).toBe("Older");
  });

  it("treats a time slightly in the future as today", () => {
    expect(conversationGroupLabel({ updated_at: new Date(now + 60_000).toISOString() }, now)).toBe(
      "Today",
    );
  });
});

describe("groupConversationsByDate", () => {
  it("returns non-empty groups in order and keeps the item order inside each group", () => {
    const items = [
      { id: "a", updated_at: at(0, 14) },
      { id: "b", updated_at: at(0, 9) },
      { id: "c", updated_at: at(3) },
      { id: "d", updated_at: at(90) },
    ];
    const groups = groupConversationsByDate(items, now);
    expect(groups.map((group) => group.label)).toEqual(["Today", "Previous 7 days", "Older"]);
    expect(groups[0]?.items.map((item) => item.id)).toEqual(["a", "b"]);
  });
});
