import { expect, test } from "@playwright/test";

import { signInAs } from "./support/auth";

test("sign-in page carries a nonce-based CSP and hydrates without violations", async ({ page }) => {
  const violations: string[] = [];
  page.on("console", (message) => {
    if (/content security policy|refused to/i.test(message.text())) violations.push(message.text());
  });
  const response = await page.goto("/sign-in");
  const csp = response?.headers()["content-security-policy"] ?? "";
  expect(csp).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]+' 'strict-dynamic'/);
  expect(csp).not.toContain("unsafe-eval");
  expect(csp).toContain("frame-ancestors 'none'");
  expect(csp).toContain("object-src 'none'");
  expect(csp).toContain(
    "connect-src 'self' http://127.0.0.1:8000 ws://127.0.0.1:1234 http://127.0.0.1:54329",
  );
  expect(response?.headers()["x-frame-options"]).toBe("DENY");
  // Hydration works only if the nonce reached Next's scripts: the theme toggle is client JS.
  await signInAs(page, "a");
  const before = await page.locator("html").getAttribute("class");
  await page.getByRole("button", { name: "Toggle theme" }).click();
  await expect(page.locator("html")).not.toHaveAttribute("class", before ?? "");
  expect(violations).toEqual([]);
});

test("each response gets a fresh nonce", async ({ page }) => {
  const nonce = async () =>
    ((await page.goto("/sign-in"))?.headers()["content-security-policy"] ?? "").match(
      /'nonce-([^']+)'/,
    )?.[1];
  const first = await nonce();
  const second = await nonce();
  expect(first).toBeTruthy();
  expect(first).not.toBe(second);
});

test("the app shell and a page view run without script CSP violations", async ({ page }) => {
  const violations: string[] = [];
  page.on("console", (message) => {
    if (/content security policy/i.test(message.text())) violations.push(message.text());
  });
  page.on("pageerror", (error) => violations.push(`pageerror: ${error.message}`));
  await signInAs(page, "a", "/inbox");
  await page.getByRole("button", { name: "Toggle theme" }).click();
  expect(violations, "app shell").toEqual([]);

  await page.getByRole("button", { name: "Create page" }).click();
  await page.waitForURL(/\/pages\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("textbox", { name: "Page title" })).toBeVisible();
  await page.waitForTimeout(1500); // let the editor mount

  // Neither scripts nor runtime <style> elements (Mantine, via the CSP nonce) are blocked.
  expect(violations, "page view").toEqual([]);
});
