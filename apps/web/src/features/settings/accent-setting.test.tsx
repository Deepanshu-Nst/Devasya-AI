import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { AccentSetting } from "./accent-setting";
import { ACCENT_INIT_SCRIPT, ACCENT_STORAGE_KEY } from "./accent-theme";

afterEach(() => {
  delete document.documentElement.dataset.accent;
  localStorage.clear();
});

describe("AccentSetting", () => {
  it("offers the four presets with Aurora selected by default", () => {
    render(<AccentSetting />);
    const group = screen.getByRole("group", { name: "Accent" });
    expect(group).toBeInTheDocument();
    for (const name of ["Aurora", "Ember", "Ocean", "Graphite"]) {
      expect(screen.getByRole("button", { name: new RegExp(`^${name}`) })).toBeInTheDocument();
    }
    expect(screen.getByTestId("accent-aurora")).toHaveAttribute("aria-pressed", "true");
  });

  it("applies the choice to <html> and stores it; the default removes the attribute", async () => {
    render(<AccentSetting />);
    await userEvent.click(screen.getByTestId("accent-ember"));
    expect(document.documentElement.dataset.accent).toBe("ember");
    expect(localStorage.getItem(ACCENT_STORAGE_KEY)).toBe("ember");
    expect(screen.getByTestId("accent-ember")).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("accent-aurora")).toHaveAttribute("aria-pressed", "false");

    await userEvent.click(screen.getByTestId("accent-aurora"));
    expect(document.documentElement.dataset.accent).toBeUndefined();
    expect(localStorage.getItem(ACCENT_STORAGE_KEY)).toBe("aurora");
  });
});

describe("ACCENT_INIT_SCRIPT", () => {
  const run = () => new Function(ACCENT_INIT_SCRIPT)();

  it("restores a stored accent before paint", () => {
    localStorage.setItem(ACCENT_STORAGE_KEY, "ocean");
    run();
    expect(document.documentElement.dataset.accent).toBe("ocean");
  });

  it("ignores unknown or default values", () => {
    localStorage.setItem(ACCENT_STORAGE_KEY, "<script>");
    run();
    expect(document.documentElement.dataset.accent).toBeUndefined();
    localStorage.setItem(ACCENT_STORAGE_KEY, "aurora");
    run();
    expect(document.documentElement.dataset.accent).toBeUndefined();
  });
});
