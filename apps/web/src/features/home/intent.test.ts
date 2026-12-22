import { describe, expect, it } from "vitest";

import { formatForText, looksLikeMarkdown } from "../inbox/capture";
import { inferIntent } from "./intent";

describe("inferIntent", () => {
  it.each([
    "What did we decide about pricing?",
    "who owns the launch plan",
    "When is the offsite",
    "where are the onboarding notes",
    "Why did churn go up",
    "how do I file expenses",
    "Which customers asked for SSO",
    "is the API frozen",
    "Are we shipping Friday",
    "does the roadmap mention mobile",
    "Did Ben reply",
    "can you remind me what Q3 goals are",
    "Pricing decision?",
  ])("treats %j as Ask", (text) => {
    expect(inferIntent(text)).toBe("ask");
  });

  it.each([
    "Add a follow-up list to the Roadmap page",
    "create a page for the offsite",
    "Make a checklist for onboarding",
    "write a summary of last week",
    "Draft release notes",
    "update the pricing page with the new tiers",
    "Change the owner of the launch plan",
    "rename Untitled to Ideas",
    "Move meeting notes under Projects",
    "turn these notes into a task list",
    "Summarize and add the decisions to Roadmap",
    "plan the Q3 offsite",
    "Schedule a review of the docs",
  ])("treats %j as Delegate", (text) => {
    expect(inferIntent(text)).toBe("delegate");
  });

  it.each([
    "Met Ana about the launch. She wants a beta in May.",
    "groceries: milk, eggs",
    "",
    "   ",
    "address the feedback later",
    "creative ideas for the offsite",
  ])("treats %j as Capture", (text) => {
    expect(inferIntent(text)).toBe("capture");
  });

  it("lets a trailing question mark win over a write verb", () => {
    expect(inferIntent("Add it to the roadmap?")).toBe("ask");
  });
});

describe("looksLikeMarkdown", () => {
  it("detects common markers", () => {
    for (const text of [
      "# Title\nbody",
      "- one\n- two",
      "1. first",
      "> quoted",
      "```\ncode\n```",
      "this is **bold**",
      "see [docs](https://example.test)",
    ]) {
      expect(looksLikeMarkdown(text)).toBe(true);
      expect(formatForText(text)).toBe("markdown");
    }
  });

  it("keeps plain prose as text", () => {
    expect(looksLikeMarkdown("Called Ana. #launch is on track - mostly.")).toBe(false);
    expect(formatForText("just a note")).toBe("text");
  });
});
