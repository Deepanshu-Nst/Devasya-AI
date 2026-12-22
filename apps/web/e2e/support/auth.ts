import { expect, type Browser, type BrowserContext, type Page } from "@playwright/test";

/**
 * The simulated accounts offered by the mock auth chooser page (NOT Google).
 * "c" has an unverified e-mail address; "d" is an unrelated verified user; "e" and "f" are
 * first-time users reserved for the M9 journeys.
 */
export type TestUser = "a" | "b" | "c" | "d" | "e" | "f";

/** Mock-auth account details (e-mails are random per server start). */
export interface TestUserInfo {
  key: TestUser;
  id: string;
  email: string;
  fullName: string;
  emailVerified: boolean;
}

const MOCK_AUTH_URL = "http://127.0.0.1:54329";

export async function testUserInfo(user: TestUser): Promise<TestUserInfo> {
  const response = await fetch(`${MOCK_AUTH_URL}/__mock/users`);
  const users = (await response.json()) as TestUserInfo[];
  const found = users.find((u) => u.key === user);
  if (!found) throw new Error(`unknown mock user ${user}`);
  return found;
}

/**
 * Signs in through the real sign-in page and PKCE callback; only the identity provider
 * is simulated by e2e/support/mock-auth-server.ts.
 */
export async function signInAs(page: Page, user: TestUser, startPath = "/sign-in"): Promise<void> {
  await page.goto(startPath);
  await page.getByRole("button", { name: "Continue with Google" }).click();
  await page.getByTestId(`choose-user-${user}`).click();
  await page.waitForURL(
    (url) => !url.pathname.startsWith("/sign-in") && !url.pathname.startsWith("/auth/"),
  );
}

/** A fresh browser context (own cookies and storage) with its own signed-in page. */
export async function newSignedInSession(
  browser: Browser,
  user: TestUser,
  startPath = "/sign-in",
): Promise<{ context: BrowserContext; page: Page }> {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, user, startPath);
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
  return { context, page };
}

let counter = 0;
/** Unique, readable page titles so concurrent tests never collide. */
export function uniqueTitle(prefix: string): string {
  counter += 1;
  return `${prefix} ${Date.now().toString(36)}${counter}${Math.random().toString(36).slice(2, 6)}`;
}
