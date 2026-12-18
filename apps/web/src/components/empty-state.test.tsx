import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { InboxView } from "@/features/inbox/inbox-view";

describe("InboxView", () => {
  it("renders the Inbox heading and an honest empty state", () => {
    render(<InboxView />);
    expect(screen.getByRole("heading", { level: 1, name: "Inbox" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Your inbox is empty" })).toBeInTheDocument();
    expect(screen.getByText("Planned for M4")).toBeInTheDocument();
  });

  it("shows every capture action as disabled", () => {
    render(<InboxView />);
    for (const name of [/Voice/, /Text/, /Documents/, /Web/]) {
      expect(screen.getByRole("button", { name })).toBeDisabled();
    }
  });
});
