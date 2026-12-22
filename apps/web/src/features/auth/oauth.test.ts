import { describe, expect, it, vi } from "vitest";

const signInWithOAuth = vi.fn();
vi.mock("@/lib/supabase/client", () => ({
  getBrowserSupabase: () => ({ auth: { signInWithOAuth } }),
}));

import { buildOAuthRedirectTo, startGoogleSignIn } from "./oauth";

describe("OAuth sign-in", () => {
  it("redirects back to /auth/callback on the configured site with the next path", () => {
    expect(buildOAuthRedirectTo("/pages/abc?x=1")).toBe(
      "http://localhost:3000/auth/callback?next=%2Fpages%2Fabc%3Fx%3D1",
    );
  });

  it("calls signInWithOAuth for Google and reports failures generically", async () => {
    signInWithOAuth.mockResolvedValueOnce({ data: {}, error: null });
    await expect(startGoogleSignIn("/inbox")).resolves.toBeNull();
    expect(signInWithOAuth).toHaveBeenCalledWith({
      provider: "google",
      options: { redirectTo: "http://localhost:3000/auth/callback?next=%2Finbox" },
    });
    signInWithOAuth.mockResolvedValueOnce({ data: {}, error: new Error("provider says secret") });
    await expect(startGoogleSignIn("/inbox")).resolves.toBe(
      "Could not start Google sign-in. Please try again.",
    );
  });
});
