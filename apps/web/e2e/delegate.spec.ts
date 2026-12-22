import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { getBlocks } from "./support/db";
import { createIndexedPage, expectSynced, uniqueWord } from "./support/knowledge";
import { waitForBlockText } from "./support/worker";

// Scenarios A and B (M4). Real: UI, API, agent worker (ARQ + LangGraph), SSE, tool registry,
// retrieval, changesets, collab document service, Yjs, PostgreSQL. SIMULATED: the LLM only
// (e2e/support/mock-llm-server.ts agent mode, scripted by [[agent:...]] directives in the
// task text).

const shotsDir = process.env.E2E_SCREENSHOTS_DIR;
async function shot(page: Page, name: string): Promise<void> {
  if (!shotsDir) return;
  mkdirSync(shotsDir, { recursive: true });
  await page.screenshot({ path: join(shotsDir, `${name}.png`), fullPage: true });
}

async function delegate(page: Page, task: string): Promise<string> {
  await page.goto("/delegate");
  await expect(page.getByRole("heading", { level: 1, name: "Agents" })).toBeVisible();
  await page.getByRole("textbox", { name: /What should the agent do/ }).fill(task);
  await page.getByTestId("delegate-submit").click();
  await expect(page).toHaveURL(/\/delegate\/runs\/[0-9a-f-]{36}$/, { timeout: 30_000 });
  return new URL(page.url()).pathname.split("/").pop() ?? "";
}

const runStatus = (page: Page) => page.getByTestId("run-detail").getByTestId("run-status").first();
const panel = (page: Page, summary: RegExp | string) =>
  page.getByRole("article", { name: summary });

test("entry points: sidebar nav and command palette open Agents", async ({ browser }) => {
  const { context, page } = await newSignedInSession(browser, "a");
  await page.goto("/inbox");
  await page
    .getByRole("navigation", { name: "Primary" })
    .getByRole("link", { name: "Agents", exact: true })
    .click();
  await expect(page).toHaveURL(/\/delegate$/);
  await expect(page.getByTestId("delegate-workspace")).not.toBeEmpty();

  await page.goto("/inbox");
  await page.keyboard.press("Control+K");
  await page.getByRole("dialog").getByRole("option", { name: "Go to Agents" }).click();
  await expect(page).toHaveURL(/\/delegate$/);
  await context.close();
});

test("A: delegate → plan → changeset → review diff → approve → page shows the change + audit", async ({
  browser,
}) => {
  test.setTimeout(240_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const source = await createIndexedPage(page, "Delegate A", [
    `# Handbook ${word}`,
    `The ${word} handbook explains how weekly planning works.`,
  ]);
  const addition = `Follow up with the ${word} team`;

  const runId = await delegate(
    page,
    `Find the ${word} handbook and add a follow-up. [[agent:search ${word} handbook]] [[agent:append ${source.id} | ${addition}]]`,
  );

  // Real progress: the plan, then the approval wait. Nothing is applied yet.
  await expect(page.getByTestId("plan-steps").getByRole("listitem")).toHaveCount(2, {
    timeout: 60_000,
  });
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "waiting_approval", {
    timeout: 90_000,
  });
  const waiting = page.getByTestId("run-waiting-approval");
  await expect(waiting).toContainText("Waiting for your approval");
  await expect(waiting.getByRole("link", { name: /Review:/ })).toHaveAttribute(
    "href",
    /\/delegate\/changesets\/[0-9a-f-]{36}$/,
  );
  await expect(page.getByTestId("run-activity")).toContainText("Proposed a change");
  const tools = page.getByTestId("tool-activity");
  // M9: readable step names (the raw tool name stays in a tooltip).
  await expect(tools).toContainText("Searched the workspace");
  await expect(tools).toContainText("Proposed an addition");
  expect(await getBlocks(source.id).then((b) => b.some((x) => x.text.includes(addition)))).toBe(
    false,
  );

  // Review panel: summary, target page, diff, operations, history.
  const review = panel(page, /Follow up/);
  await expect(review).toBeVisible();
  await expect(review.getByTestId("changeset-status")).toHaveText("Awaiting approval");
  await expect(review.getByRole("link", { name: source.title })).toBeVisible();
  const added = review.locator('[data-diff-kind="added"]');
  await expect(added.first()).toContainText(addition);
  await expect(review.getByTestId("changeset-operations")).toContainText("Insert 1 block");
  await expect(review.getByTestId("changeset-history")).toContainText("Proposed");
  await shot(page, "delegate-run-detail-waiting");

  // Approve: the status comes from the server response.
  await review.getByTestId("changeset-approve").click();
  await expect(review.getByTestId("changeset-status")).toHaveText("Applied", { timeout: 60_000 });
  await expect(review.getByTestId("changeset-history")).toContainText("Approved");
  await expect(review.getByTestId("changeset-history")).toContainText("Applied");
  await expect(review.getByTestId("changeset-outcome")).toContainText("applied");
  await shot(page, "changeset-review-applied");

  // The run resumes (real events), finishes and cites the page it searched.
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "completed", {
    timeout: 90_000,
  });
  const summary = page.getByTestId("run-summary");
  await expect(summary).toContainText("for your approval");
  const chip = summary.getByTestId("citation-chip").first();
  await expect(chip).toBeVisible();
  await expect(page.getByTestId("source-item").filter({ hasText: source.title })).toBeVisible();
  await shot(page, "delegate-run-detail-completed");

  // The page shows the change.
  await review.getByTestId("changeset-open-page").click();
  await expect(page).toHaveURL(new RegExp(`/pages/${source.id}$`));
  await expect(page.getByTestId("page-editor")).toContainText(addition, { timeout: 30_000 });
  await waitForBlockText(source.id, addition);

  // History lists the run; the citation opens the source page.
  await page.goto("/delegate");
  await expect(
    page.getByTestId("run-history-item").filter({ hasText: word }).first(),
  ).toContainText("follow-up");
  await page.goto(`/delegate/runs/${runId}`);
  await page.getByTestId("run-summary").getByTestId("citation-chip").first().click();
  await expect(page).toHaveURL(new RegExp(`/pages/${source.id}`));
  await context.close();
});

test("B: reject leaves the page unchanged; approve another; undo keeps an unrelated edit", async ({
  browser,
}) => {
  test.setTimeout(240_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const target = await createIndexedPage(page, "Delegate B", [
    `Intro ${word} line`,
    `Tail ${word} line`,
  ]);
  const rejectText = `Reject ${word} proposal`;
  const keepText = `Keep ${word} proposal`;

  await delegate(
    page,
    `Add two proposals. [[agent:append ${target.id} | ${rejectText}]] [[agent:append ${target.id} | ${keepText}]]`,
  );
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "waiting_approval", {
    timeout: 90_000,
  });
  const rejectPanel = panel(page, new RegExp(rejectText));
  const keepPanel = panel(page, new RegExp(keepText));
  await expect(rejectPanel).toBeVisible();
  await expect(keepPanel).toBeVisible();

  // Reject needs a confirmation (focus moves into the dialog), then closes the proposal.
  await rejectPanel.getByTestId("changeset-reject").click();
  const dialog = page.getByRole("dialog", { name: "Reject this proposal?" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toBeHidden();
  await expect(rejectPanel.getByTestId("changeset-status")).toHaveText("Awaiting approval");
  await rejectPanel.getByTestId("changeset-reject").click();
  await page.getByTestId("changeset-confirm").click();
  await expect(rejectPanel.getByTestId("changeset-status")).toHaveText("Rejected", {
    timeout: 30_000,
  });
  await expect(rejectPanel.getByTestId("changeset-approve")).toHaveCount(0);
  expect((await getBlocks(target.id)).some((b) => b.text.includes(rejectText))).toBe(false);

  // Approve the other one.
  await keepPanel.getByTestId("changeset-approve").click();
  await expect(keepPanel.getByTestId("changeset-status")).toHaveText("Applied", {
    timeout: 60_000,
  });
  await waitForBlockText(target.id, keepText);
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "completed", {
    timeout: 90_000,
  });
  const changesetHref = await keepPanel.locator("xpath=following-sibling::a").getAttribute("href");

  // Meanwhile an unrelated edit is made in the editor, in a block the change did not touch.
  await page.goto(`/pages/${target.id}`);
  const editor = page.getByTestId("page-editor");
  await expect(editor).toContainText(keepText, { timeout: 30_000 });
  await expect(editor).not.toContainText(rejectText);
  await editor.getByText(`Intro ${word} line`).click();
  await page.keyboard.press("End");
  await page.keyboard.type(" EDITED");
  await expectSynced(page);
  await waitForBlockText(target.id, "EDITED");

  // Undo from the changeset's own route: its change goes, the unrelated edit stays.
  await page.goto(changesetHref ?? "/delegate");
  const review = page.getByTestId("changeset-review");
  await expect(review.getByTestId("changeset-status")).toHaveText("Applied");
  await review.getByTestId("changeset-undo").click();
  await expect(page.getByRole("dialog", { name: "Undo this change?" })).toBeVisible();
  await page.getByTestId("changeset-confirm").click();
  await expect(review.getByTestId("changeset-status")).toHaveText("Reverted", { timeout: 60_000 });
  await expect(review.getByTestId("changeset-history")).toContainText("Reverted");
  await shot(page, "changeset-review-undone");

  const finalBlocks = await (async () => {
    for (let i = 0; i < 40; i += 1) {
      const blocks = await getBlocks(target.id);
      if (!blocks.some((b) => b.text.includes(keepText))) return blocks;
      await page.waitForTimeout(500);
    }
    return getBlocks(target.id);
  })();
  const texts = finalBlocks.map((b) => b.text);
  expect(texts.some((t) => t.includes(keepText))).toBe(false);
  expect(texts.some((t) => t.includes(rejectText))).toBe(false);
  expect(texts.some((t) => t.includes(`Intro ${word} line EDITED`))).toBe(true);
  expect(texts.some((t) => t.includes(`Tail ${word} line`))).toBe(true);
  await context.close();
});

test("run with a planner failure shows the error and Retry resumes it", async ({ browser }) => {
  test.setTimeout(180_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  await delegate(page, `Think about ${word} first. [[agent:flaky-plan]]`);
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "failed", { timeout: 90_000 });
  const error = page.getByTestId("run-error");
  await expect(error).toContainText("did not return a usable plan");
  await expect(page.getByTestId("run-cancel")).toHaveCount(0);
  await page.getByTestId("run-retry").click();
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "completed", {
    timeout: 90_000,
  });
  await expect(page.getByTestId("run-error")).toHaveCount(0);
  await expect(page.getByTestId("plan-steps").getByRole("listitem")).toHaveCount(1);
  await context.close();
});

test("a run can be cancelled while it works", async ({ browser }) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  await delegate(page, `Take your time. [[agent:slow]]`);
  const cancel = page.getByTestId("run-cancel");
  await expect(cancel).toBeVisible();
  await cancel.click();
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "cancelled", {
    timeout: 60_000,
  });
  await expect(page.getByTestId("run-cancel")).toHaveCount(0);
  await context.close();
});
