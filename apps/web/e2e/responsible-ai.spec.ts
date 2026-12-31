import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession, signInAs, testUserInfo } from "./support/auth";

// M8 Responsible AI dashboard. Real: UI, API (owner-only routes over stored rows and report
// files), PostgreSQL. Identities come from the SIMULATED OAuth chooser (mock auth server).

const raiResponse = (page: Page, path: string) =>
  page.waitForResponse((r) => {
    const url = new URL(r.url());
    return url.pathname.includes("/responsible-ai/") && url.pathname.endsWith(path);
  });

test("an owner sees the dashboard sections with real or empty data", async ({ browser }) => {
  const { context, page } = await newSignedInSession(browser, "a");

  // V0/V1: owners reach it from Settings → Advanced (closed by default).
  await page.goto("/settings");
  const overview = raiResponse(page, "/overview");
  const events = raiResponse(page, "/security-events");
  const models = raiResponse(page, "/models");
  const evaluations = raiResponse(page, "/evaluations");
  const advanced = page.getByTestId("settings-advanced");
  await advanced.locator("summary").click();
  await expect(advanced).toHaveAttribute("open", "");
  await advanced.getByRole("link", { name: /Responsible AI/ }).click();
  await expect(page).toHaveURL(/\/responsible-ai$/);
  for (const response of [overview, events, models, evaluations]) {
    expect((await response).status()).toBe(200);
  }

  await expect(page.getByRole("heading", { level: 1, name: "Responsible AI" })).toBeVisible();
  await expect(page.getByTestId("rai-overview")).toBeVisible();
  for (const card of [
    "rai-security-card",
    "rai-agent-card",
    "rai-ask-card",
    "rai-graph-card",
    "rai-retention-card",
  ]) {
    await expect(page.getByTestId(card)).toBeVisible();
  }
  // Each table shows rows or its empty state, never both, never an error.
  for (const [rows, empty] of [
    ["rai-events", "rai-events-empty"],
    ["rai-models", "rai-models-empty"],
    ["rai-evaluations", "rai-evaluations-empty"],
  ] as const) {
    await expect(page.getByTestId(rows).or(page.getByTestId(empty))).toHaveCount(1);
  }
  await expect(page.getByTestId("rai-error")).toHaveCount(0);
  await expect(page.getByTestId("rai-limitations")).toContainText("synthetic");

  // Filtering security events is a new request with the category.
  const filtered = page.waitForResponse(
    (r) => r.url().includes("/responsible-ai/security-events") && r.url().includes("category="),
  );
  await page.getByTestId("rai-category").selectOption("prompt_injection");
  expect((await filtered).status()).toBe(200);
  await context.close();
});

test("a non-owner gets no access", async ({ browser }) => {
  test.setTimeout(120_000);
  // User "b" joins user d's personal workspace as an editor. (d's workspace stays without
  // pages, which safety.spec.ts relies on; user a's member list is checked by sharing.spec.ts.)
  const owner = await newSignedInSession(browser, "d", "/settings/members");
  const ownerPage = owner.page;
  const emailB = (await testUserInfo("b")).email;
  await ownerPage.getByLabel("E-mail address").fill(emailB);
  await ownerPage.getByLabel("Role", { exact: true }).selectOption("editor");
  await ownerPage.getByRole("button", { name: "Create invite link" }).click();
  const link = await ownerPage.getByTestId("invite-link").inputValue();
  const workspaceName = (await ownerPage.getByTestId("workspace-name").textContent()) ?? "";

  const guestContext = await browser.newContext();
  const guest = await guestContext.newPage();
  await signInAs(guest, "b", link);
  await guest.getByRole("button", { name: "Accept invitation" }).click();
  await guest.waitForURL(/\/pages$/);
  await expect(guest.getByTestId("workspace-name")).toHaveText(workspaceName);

  // No nav entry; Settings → Advanced offers the graph but not Responsible AI, and the page
  // says it is not available without calling the owner routes.
  const sidebar = guest.getByRole("complementary", { name: "Sidebar" });
  await expect(sidebar.getByRole("link", { name: "Knowledge graph" })).toHaveCount(0);
  await expect(sidebar.getByRole("link", { name: /Responsible AI/ })).toHaveCount(0);
  await guest.goto("/settings");
  const advanced = guest.getByTestId("settings-advanced");
  await advanced.locator("summary").click();
  await expect(advanced.getByRole("link", { name: "Knowledge graph" })).toBeVisible();
  await expect(advanced.getByRole("link", { name: /Responsible AI/ })).toHaveCount(0);
  const calls: string[] = [];
  guest.on("request", (r) => {
    // API calls only: the page's own JS chunk path also contains "/responsible-ai/".
    if (r.url().includes("/api/v1/") && r.url().includes("/responsible-ai/")) calls.push(r.url());
  });
  await guest.goto("/responsible-ai");
  await expect(guest.getByRole("heading", { level: 1, name: "Not available" })).toBeVisible();
  expect(calls).toEqual([]);

  // Clean up: the owner removes the guest again.
  await ownerPage.goto("/settings/members");
  const row = ownerPage.getByTestId("member-row").filter({ hasText: emailB });
  await row.getByRole("button", { name: /^Actions for/ }).click();
  await ownerPage.getByRole("menuitem", { name: "Remove from workspace" }).click();
  await ownerPage.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(ownerPage.getByTestId("member-row").filter({ hasText: emailB })).toHaveCount(0);
  await guestContext.close();
  await owner.context.close();
});
