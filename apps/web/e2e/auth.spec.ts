import { expect, test } from "@playwright/test";

import { signInAs } from "./support/auth";

// All sign-ins here use the SIMULATED OAuth account chooser of the mock auth server.

test.describe("unauthenticated", () => {
  test("protected routes redirect to /sign-in and remember the destination", async ({ page }) => {
    await page.goto("/pages");
    await expect(page).toHaveURL(/\/sign-in\?next=%2Fpages$/);
    await expect(page.getByRole("heading", { level: 1, name: "Devasya" })).toBeVisible();
    await expect(page.getByText("The workspace that keeps itself up to date.")).toBeVisible();
    await expect(page.getByText("Talk. Ask. Delegate.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Continue with Google" })).toBeEnabled();
  });

  test("the root and a page URL also require sign-in", async ({ page }) => {
    await page.goto("/");
    await expect(page).toHaveURL(/\/sign-in$/);
    await page.goto("/pages/00000000-0000-4000-8000-000000000000");
    await expect(page).toHaveURL(/\/sign-in\?next=/);
  });

  test("an OAuth error is shown without leaking details", async ({ page }) => {
    await page.goto("/auth/callback?error=access_denied&error_description=secret+detail");
    await expect(page).toHaveURL(/\/sign-in\?error=access_denied$/);
    await expect(
      page.getByRole("alert").filter({ hasText: "cancelled or not allowed" }),
    ).toBeVisible();
    await expect(page.getByText("secret detail")).toHaveCount(0);
  });

  test("a callback without a code or with a bad code fails safely", async ({ page }) => {
    await page.goto("/auth/callback");
    await expect(page).toHaveURL(/\/sign-in\?error=missing_code$/);
    await page.goto("/auth/callback?code=not-a-real-code&next=//evil.example");
    await expect(page).toHaveURL(/^http:\/\/localhost:3000\/sign-in\?error=exchange_failed$/);
  });

  test("sign-out rejects GET and cross-origin POST", async ({ request }) => {
    expect((await request.get("/auth/sign-out", { maxRedirects: 0 })).status()).toBe(405);
    const forged = await request.post("/auth/sign-out", {
      headers: { Origin: "https://evil.example" },
      maxRedirects: 0,
    });
    expect(forged.status()).toBe(403);
  });
});

test.describe("signing in and out", () => {
  test("user A signs in, sees the workspace, lands on the requested page", async ({ page }) => {
    await signInAs(page, "a", "/pages");
    await expect(page).toHaveURL(/\/pages$/);
    await expect(page.getByRole("heading", { level: 1, name: "Pages" })).toBeVisible();
    await expect(page.getByTestId("workspace-name")).toBeVisible();
    await page.getByRole("button", { name: /Account menu for Alice Tester/ }).click();
    await expect(page.getByRole("menuitem", { name: "Sign out" })).toBeVisible();
  });

  test("a signed-in user visiting /sign-in is sent to the chat (Home)", async ({ page }) => {
    await signInAs(page, "a");
    await page.goto("/sign-in");
    await expect(page).toHaveURL(/\/ask$/);
  });

  test("an unsafe next parameter is ignored after sign-in", async ({ page }) => {
    await signInAs(page, "a", "/sign-in?next=%2F%2Fevil.example");
    await expect(page).toHaveURL(/^http:\/\/localhost:3000\/ask$/);
  });

  test("sign-out ends access: back to /sign-in and routes are protected again", async ({
    page,
  }) => {
    await signInAs(page, "a", "/ask");
    await page.getByRole("button", { name: /Account menu for/ }).click();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/sign-in$/);
    await page.goto("/pages");
    await expect(page).toHaveURL(/\/sign-in\?next=%2Fpages$/);
    const cookies = await page.context().cookies();
    expect(cookies.filter((c) => c.name.startsWith("sb-") && c.value !== "")).toHaveLength(0);
  });
});
