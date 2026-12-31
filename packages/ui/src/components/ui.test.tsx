import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Aurora } from "./aurora";
import { Avatar, AvatarFallback } from "./avatar";
import { BrandMark } from "./brand-mark";
import { Button } from "./button";
import { Spinner } from "./spinner";
import { EmptyState } from "./empty-state";
import { SuccessCheck } from "./success-check";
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
  it("renders title and description", () => {
    render(<EmptyState icon={Inbox} title="Nothing here" description="Soon." />);
    expect(screen.getByRole("heading", { name: "Nothing here" })).toBeInTheDocument();
    expect(screen.getByText("Soon.")).toBeInTheDocument();
  });
});

describe("Spinner and Avatar", () => {
  it("announces the spinner label", () => {
    render(<Spinner label="Saving" />);
    expect(screen.getByRole("status").textContent).toContain("Saving");
  });

  it("shows the fallback when there is no image", () => {
    render(
      <Avatar>
        <AvatarFallback>AB</AvatarFallback>
      </Avatar>,
    );
    expect(screen.getByText("AB").textContent).toBe("AB");
  });
});

describe("Brand components", () => {
  it("renders the brand mark as decorative by default and as an image with a title", () => {
    const { container, rerender } = render(<BrandMark />);
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    rerender(<BrandMark title="Devasya" />);
    expect(screen.getByRole("img", { name: "Devasya" })).toBeInTheDocument();
  });

  it("gives each mark its own gradient id", () => {
    const { container } = render(
      <>
        <BrandMark />
        <BrandMark />
      </>,
    );
    const ids = [...container.querySelectorAll("linearGradient")].map((node) => node.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const id of ids) expect(id).toMatch(/^[a-zA-Z0-9-]+$/);
  });

  it("keeps the aurora and the success check out of the accessibility tree", () => {
    const { container } = render(
      <>
        <Aurora />
        <SuccessCheck />
      </>,
    );
    for (const node of container.children) expect(node).toHaveAttribute("aria-hidden", "true");
  });
});
