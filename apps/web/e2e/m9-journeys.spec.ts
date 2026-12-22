import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession, uniqueTitle } from "./support/auth";
import { expectSynced, uniqueWord } from "./support/knowledge";
import { waitForBlockText, waitForIndexed } from "./support/worker";

/**
 * M9 core journeys, end to end, as a FIRST-TIME user.
 *
 * Real: web app (production build), API, Postgres (isolated `devasya_e2e`), Redis DB 1,
 * collab document service and projection, outbox worker, local embeddings + reranker, the
 * agent worker, changeset apply/undo.
 * SIMULATED: sign-in (mock Supabase Auth, no Google) and the LLM (mock OpenAI-compatible
 * server: Ask echoes the top evidence, agents follow `[[agent:...]]` directives). Nothing here
 * measures answer or agent quality.
 */

const composer = (page: Page) => page.getByTestId("universal-composer");
const composerText = (page: Page) => composer(page).locator("textarea");

async function chooseIntent(page: Page, intent: "Ask" | "Capture" | "Delegate"): Promise<void> {
  await composer(page)
    .getByRole("group", { name: "What should Devasya do?" })
    .getByRole("button", { name: intent, exact: true })
    .click();
}

/** Search through ⌘K (the text was indexed first, as a user would see seconds later). */
async function paletteFinds(page: Page, query: string, expected: string): Promise<void> {
  await page.getByRole("button", { name: "Search and commands" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByPlaceholder("Search pages or type a command…").fill(query);
  await expect(
    dialog.getByTestId("palette-search-result").filter({ hasText: expected }).first(),
  ).toBeVisible({ timeout: 30_000 });
}

test("a first-time user captures, writes, searches, asks, delegates, reviews and undoes", async ({
  browser,
}) => {
  test.setTimeout(300_000);
  const { context, page } = await newSignedInSession(browser, "e", "/sign-in");
  const word = uniqueWord("m9");

  // 1. New user lands on Home and can tell what Devasya does.
  await expect(page).toHaveURL(/\/home$/);
  await expect(page.getByRole("heading", { level: 1, name: /^Welcome/ })).toBeVisible();
  const main = page.getByRole("main");
  await expect(main).toContainText(/Talk/);
  await expect(main).toContainText(/Ask/);
  await expect(main).toContainText(/Delegate/);
  await expect(main).not.toContainText(/\bM[1-9]\b|Coming in|Planned for/);

  // 2. Onboarding is shown for an empty workspace and offers real first actions.
  const onboarding = page.getByTestId("onboarding");
  await expect(onboarding).toBeVisible();
  await expect(onboarding.getByRole("link", { name: /Capture a note/i })).toBeVisible();

  // 3. Text capture from the universal composer.
  const note = `Atlas ${word} launch moves to 14 March. Maya Chen owns the plan.`;
  await composerText(page).fill(note);
  await chooseIntent(page, "Capture");
  await composer(page).getByTestId("composer-submit").click();
  const saved = page.getByTestId("composer-captured");
  await expect(saved).toBeVisible({ timeout: 30_000 });
  await saved.getByRole("link", { name: "Open page" }).click();
  await expect(page).toHaveURL(/\/pages\/[0-9a-f-]{36}$/);
  await expect(page.getByTestId("page-editor")).toContainText(note, { timeout: 30_000 });

  // 4. Create and edit a page.
  const capturePath = new URL(page.url()).pathname;
  await page
    .getByRole("navigation", { name: "Primary" })
    .getByRole("link", { name: "Pages", exact: true })
    .click();
  await expect(page).toHaveURL(/\/pages$/);
  await page
    .getByRole("button", { name: /Create (your first )?page|New page/ })
    .first()
    .click();
  // Wait for the NEW page, never the capture's page that was open before.
  await page.waitForURL(
    (url) => /^\/pages\/[0-9a-f-]{36}$/.test(url.pathname) && url.pathname !== capturePath,
  );
  const pageId = new URL(page.url()).pathname.split("/").pop() ?? "";
  const title = uniqueTitle(`Decisions ${word}`);
  await page.getByRole("textbox", { name: "Page title" }).fill(title);
  await expect(page.getByTestId("title-save-status").filter({ hasText: /^Saved$/ })).toBeVisible();
  const editable = page.getByTestId("page-editor").locator('[contenteditable="true"]').first();
  await editable.click();
  const topic = uniqueWord("pg");
  const decision = `We chose Postgres for ${topic} because it has row level security.`;
  await page.keyboard.type(decision);
  await expectSynced(page);

  // 5. Search for it through ⌘K and open the block (once collab, projection and embedding
  // have processed the edit; the UI shows "indexing" until then).
  await waitForBlockText(pageId, topic, 150_000);
  await waitForIndexed(pageId);
  await paletteFinds(page, `Postgres ${topic}`, topic);
  await page
    .getByRole("dialog")
    .getByTestId("palette-search-result")
    .filter({ hasText: topic })
    .first()
    .click();
  await expect(page).toHaveURL(new RegExp(`/pages/${pageId}`));

  // 6. Ask from Home with grounded citations.
  await page.goto("/home");
  await composerText(page).fill(`Why did we choose Postgres for ${topic}?`);
  await expect(composer(page).getByTestId("composer-intent")).toContainText("Ask");
  await composer(page).getByTestId("composer-submit").click();
  await expect(page).toHaveURL(/\/ask/);
  const answer = page.getByTestId("assistant-message").first();
  await expect(answer).toBeVisible({ timeout: 120_000 });
  const chip = answer.getByTestId("citation-chip").first();
  await expect(chip).toBeVisible();
  await expect(
    answer.getByTestId("source-item").filter({ hasText: title.slice(0, 20) }),
  ).toBeVisible();

  // 7. Honest abstention for something not in the workspace.
  const box = page.getByRole("textbox", { name: "Your question" });
  await box.fill("What is our policy on quarterly lunar expeditions?");
  await box.press("Enter");
  const second = page.getByTestId("assistant-message").nth(1);
  await expect(second).toContainText(/not enough information|does not contain/i, {
    timeout: 120_000,
  });
  await expect(second.getByTestId("citation-chip")).toHaveCount(0);

  // 8-9. Delegate from Home; progress is real.
  await page.goto("/home");
  const addition = `Confirm the ${word} venue`;
  await composerText(page).fill(
    `Add a follow-up to the decisions page [[agent:append ${pageId} | - [ ] ${addition}]]`,
  );
  await expect(composer(page).getByTestId("composer-intent")).toContainText("Delegate");
  await expect(composer(page).getByTestId("composer-route")).toContainText("Devasya will");
  await composer(page).getByTestId("composer-submit").click();
  await expect(page).toHaveURL(/\/delegate\/runs\/[0-9a-f-]{36}$/, { timeout: 30_000 });
  const runStatus = page.getByTestId("run-detail").getByTestId("run-status").first();
  await expect(runStatus).toHaveAttribute("data-run-status", "waiting_approval", {
    timeout: 90_000,
  });
  await expect(page.getByTestId("run-activity")).toContainText("Proposed a change");

  // 10-11. The proposal is on Home and in Review; approve it.
  await page.goto("/home");
  const pending = page.getByRole("list", { name: "Needs your review" });
  await expect(pending).toContainText(addition, { timeout: 30_000 });
  await page
    .getByRole("navigation", { name: "Primary" })
    .getByRole("link", { name: /^Review/ })
    .click();
  const row = page.getByTestId("review-row").filter({ hasText: addition }).first();
  await expect(row).toBeVisible();
  await row.getByRole("link").first().click();
  await expect(page).toHaveURL(/\/delegate\/changesets\/[0-9a-f-]{36}$/);
  await page.getByTestId("changeset-approve").click();
  await expect(page.getByTestId("changeset-status")).toHaveText("Applied", { timeout: 60_000 });
  const changesetUrl = page.url();
  await page.goto(`/pages/${pageId}`);
  await expect(page.getByTestId("page-editor")).toContainText(addition, { timeout: 30_000 });

  // 12. Undo restores the page (one confirmation, no second approval).
  await page.goto(changesetUrl);
  await page.getByTestId("changeset-undo").click();
  await expect(page.getByRole("dialog", { name: "Undo this change?" })).toBeVisible();
  await page.getByTestId("changeset-confirm").click();
  await expect(page.getByTestId("changeset-status")).toHaveText("Reverted", { timeout: 60_000 });
  await page.goto(`/pages/${pageId}`);
  await expect(page.getByTestId("page-editor")).not.toContainText(addition, { timeout: 30_000 });

  // The run reached its real end state after the decision.
  await page.goto("/delegate");
  await expect(page.getByTestId("run-history-item").first()).toBeVisible();

  // 13. Home shows the activity.
  await page.goto("/home");
  const activity = page.getByRole("list", { name: "Recent activity" });
  await expect(activity).toContainText(/Add a follow-up/);
  await expect(page.getByRole("list", { name: "Recent pages" })).toContainText(title.slice(0, 20));
  await expect(page.getByRole("list", { name: "Needs your review" })).toHaveCount(0);
  await context.close();
});

test("Capture page imports a Markdown file and lists it", async ({ browser }) => {
  // "b" already has pages from other specs; "f" must stay empty for the onboarding test.
  const { context, page } = await newSignedInSession(browser, "b");
  const word = uniqueWord("imp");
  await page.goto("/inbox");
  await expect(page.getByRole("heading", { level: 1, name: "Capture" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Import file" })).toBeEnabled();
  await page.getByTestId("capture-file").setInputFiles({
    name: `meeting-${word}.md`,
    mimeType: "text/markdown",
    buffer: Buffer.from(`# Meeting ${word}\n\n- Decision: ship on Friday\n`),
  });
  await expect(page.getByTestId("capture-saved")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("main")).toContainText(`meeting-${word}`);
  await context.close();
});

test("the sample workspace is separate, labelled and removable", async ({ browser }) => {
  const { context, page } = await newSignedInSession(browser, "f");
  await page.goto("/home");
  await page
    .getByTestId("onboarding")
    .getByRole("button", { name: /sample workspace/i })
    .click();
  const banner = page.getByTestId("sample-banner");
  await expect(banner).toBeVisible({ timeout: 60_000 });
  await expect(banner).toContainText(/demo/i);
  await expect(page.getByTestId("workspace-name")).toContainText(/Sample/);
  await page.goto("/pages");
  await expect(page.getByRole("main")).toContainText("Project Atlas", { timeout: 30_000 });

  await page
    .getByTestId("sample-banner")
    .getByRole("button", { name: /Remove sample/i })
    .click();
  await page.getByRole("dialog").getByRole("button", { name: "Remove", exact: true }).click();
  await expect(page.getByTestId("sample-banner")).toHaveCount(0, { timeout: 30_000 });
  await expect(page.getByTestId("workspace-name")).not.toContainText(/Sample/);
  await context.close();
});
