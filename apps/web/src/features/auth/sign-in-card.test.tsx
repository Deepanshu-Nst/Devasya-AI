import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { SignInCard } from "./sign-in-card";

const base = { nextPath: "/pages", errorMessage: null, noticeMessage: null, configured: true };

describe("SignInCard", () => {
  it("shows the brand, positioning and the Google button", () => {
    render(<SignInCard {...base} />);
    expect(screen.getByRole("heading", { level: 1, name: "Devasya" })).toBeInTheDocument();
    expect(screen.getByText("The workspace that keeps itself up to date.")).toBeInTheDocument();
    expect(screen.getByText("Talk. Ask. Delegate.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue with Google" })).toBeEnabled();
  });

  it("starts sign-in with the validated next path and shows a loading state", async () => {
    const onSignIn = vi.fn(() => new Promise<string | null>(() => undefined)); // navigating away
    render(<SignInCard {...base} onSignIn={onSignIn} />);
    await userEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect(onSignIn).toHaveBeenCalledWith("/pages");
    const button = screen.getByRole("button", { name: /Redirecting/ });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
  });

  it("shows an error and re-enables the button when sign-in cannot start", async () => {
    const onSignIn = vi.fn(async () => "Could not start Google sign-in. Please try again.");
    render(<SignInCard {...base} onSignIn={onSignIn} />);
    await userEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not start Google sign-in");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Continue with Google" })).toBeEnabled(),
    );
  });

  it("handles a thrown error", async () => {
    const onSignIn = vi.fn(async () => {
      throw new Error("config");
    });
    render(<SignInCard {...base} onSignIn={onSignIn} />);
    await userEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("renders callback errors and the session-expired notice", () => {
    render(
      <SignInCard
        {...base}
        errorMessage="We could not complete sign-in."
        noticeMessage="Your session has expired."
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("We could not complete sign-in.");
    expect(screen.getByRole("status")).toHaveTextContent("Your session has expired.");
  });

  it("disables sign-in when Supabase is not configured", () => {
    render(<SignInCard {...base} configured={false} />);
    expect(screen.getByRole("button", { name: "Continue with Google" })).toBeDisabled();
  });
});
