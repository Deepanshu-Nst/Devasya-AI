import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { ChangesetPreview } from "@/lib/api/changesets-schemas";

import { DiffView } from "./diff-view";

const block = (id: string, text: string) => ({
  block_id: id,
  type: "paragraph",
  text,
  depth: 0,
  props: {},
});

const preview: ChangesetPreview = {
  page_title: "Roadmap",
  title_change: { from: "Old", to: "New" },
  move: null,
  diff_truncated: false,
  diff: [
    { kind: "unchanged", before: block("a", "keep me"), after: block("a", "keep me") },
    { kind: "changed", before: block("b", "the quick fox"), after: block("b", "the slow fox") },
    { kind: "added", before: null, after: block("c", "brand new") },
    { kind: "removed", before: block("d", "deleted line"), after: null },
  ],
};

describe("DiffView", () => {
  it("renders added, removed and changed blocks with before/after text and hides unchanged", async () => {
    render(<DiffView preview={preview} />);
    const entries = screen.getAllByTestId("diff-entry");
    expect(entries.map((e) => e.getAttribute("data-diff-kind"))).toEqual([
      "changed",
      "added",
      "removed",
    ]);
    const changed = entries[0]!;
    expect(within(changed).getByTestId("diff-before")).toHaveTextContent("the quick fox");
    expect(within(changed).getByTestId("diff-after")).toHaveTextContent("the slow fox");
    expect(within(changed).getByTestId("diff-inline").querySelector("del")).toHaveTextContent(
      "quick",
    );
    expect(within(changed).getByTestId("diff-inline").querySelector("ins")).toHaveTextContent(
      "slow",
    );
    expect(within(entries[1]!).getByTestId("diff-after")).toHaveTextContent("brand new");
    expect(within(entries[2]!).getByTestId("diff-before")).toHaveTextContent("deleted line");
    expect(screen.getByTestId("diff-title-change")).toHaveTextContent("Old");
    expect(screen.getByTestId("diff-stats")).toHaveTextContent("1 added, 1 changed, 1 removed");

    await userEvent.click(screen.getByRole("button", { name: /Show 1 unchanged block/ }));
    expect(screen.getAllByTestId("diff-entry")).toHaveLength(4);
  });

  it("says so when nothing changed", () => {
    render(<DiffView preview={{ ...preview, title_change: null, diff: [] }} />);
    expect(screen.getByText(/no block changes to show/i)).toBeInTheDocument();
  });
});
