import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Button } from "./button";
import { EmptyState } from "./empty-state";
import { Inbox } from "lucide-react";

describe("Button", () => {
  it("renders an accessible button that can be disabled", () => {
    render(<Button disabled>Save</Button>);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("renders as the child element with asChild", () => {
    render(
      <Button asChild>
        <a href="/inbox">Go</a>
      </Button>,
    );
    expect(screen.getByRole("link", { name: "Go" })).toHaveAttribute("href", "/inbox");
  });
});

describe("EmptyState", () => {
  it("renders title, description and planned milestone badge", () => {
    render(<EmptyState icon={Inbox} title="Nothing here" description="Soon." plannedFor="M2" />);
    expect(screen.getByRole("heading", { name: "Nothing here" })).toBeInTheDocument();
    expect(screen.getByText("Planned for M2")).toBeInTheDocument();
  });
});
