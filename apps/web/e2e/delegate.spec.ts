import { expect, test } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { openTaskDetails, runStatus, shot, startTask } from "./support/chat";
import { getBlocks } from "./support/db";
import { createIndexedPage, expectSynced, uniqueWord } from "./support/knowledge";
import { poll, waitForBlockText } from "./support/worker";

// Scenarios A and B (M4), from the V0/V1 chat. Real: UI, API, agent worker (ARQ +
// LangGraph), SSE, tool registry, retrieval, changesets, collab document service, Yjs,
// PostgreSQL. SIMULATED: the LLM only (e2e/support/mock-llm-server.ts agent mode, scripted
// by [[agent:...]] directives in the task text).
//
// Tasks start from the chat composer: a message that starts with an editing verb and names a
// page ("Update the … page …") is started as a task (features/ask/route-message.ts). The task
// card in the thread shows status and each proposed change with Approve / Reject / Undo; the
// task page (/delegate/runs/<id>, "Details" collapsed) keeps the full trace.

test("the task entry points are gone from the navigation and the palette", async ({ browser }) => {
  const { context, page } = await newSignedInSession(browser, "a");
  await page.goto("/ask");
  const sidebar = page.getByRole("complementary", { name: "Sidebar" });
  await expect(sidebar.getByRole("link", { name: "Agents", exact: true })).toHaveCount(0);
  await page.keyboard.press("Control+K");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("option", { name: "Go to Agents" })).toHaveCount(0);
  await page.keyboard.press("Escape");
  // The old composer page sends people back to the chat.
  await page.goto("/delegate");
  await expect(page).toHaveURL(/\/ask$/);
  await context.close();
});

test("A: task from the chat → proposed change in the card → approve → page shows it + audit", async ({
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

  await page.goto("/ask");
  const { card, runId } = await startTask(
    page,
    `Update the ${word} handbook page with a follow-up. [[agent:search ${word} handbook]] [[agent:append ${source.id} | ${addition}]]`,
  );
  await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/);

  // The card: real status, then the proposed change with its diff. Nothing is applied yet.
  await expect(card.getByTestId("task-status")).toHaveAttribute("data-phase", "review", {
    timeout: 90_000,
  });
  await expect(card.getByTestId("task-status")).toContainText("Waiting for your review");
  const change = card.getByTestId("task-change").first();
  await expect(change).toHaveAttribute("data-changeset-status", "awaiting_approval");
  await expect(change.locator('[data-diff-kind="added"]').first()).toContainText(addition);
  expect(await getBlocks(source.id).then((b) => b.some((x) => x.text.includes(addition)))).toBe(
    false,
  );
  // The sidebar shows that something waits for review.
  await expect(page.getByTestId("nav-badge-review")).toBeVisible();
  await shot(page, "task-card-waiting");

  // Deep check on the task page: plan, activity and tools are under "Details".
  await openTaskDetails(page, runId);
  await expect(page.getByTestId("plan-steps").getByRole("listitem")).toHaveCount(2);
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "waiting_approval");
  const waiting = page.getByTestId("run-waiting-approval");
  await expect(waiting).toContainText("Waiting for your approval");
  await expect(waiting.getByRole("link", { name: /Review:/ })).toHaveAttribute(
    "href",
    /\/delegate\/changesets\/[0-9a-f-]{36}$/,
  );
  await expect(page.getByTestId("run-activity")).toContainText("Proposed a change");
  const tools = page.getByTestId("tool-activity");
  await expect(tools).toContainText("Searched the workspace");
  await expect(tools).toContainText("Proposed an addition");
  const review = page.getByRole("article", { name: /Follow up/ });
  await expect(review.getByTestId("changeset-status")).toHaveText("Awaiting approval");
  await expect(review.getByRole("link", { name: source.title })).toBeVisible();
  await expect(review.getByTestId("changeset-operations")).toContainText("Insert 1 block");
  await expect(review.getByTestId("changeset-history")).toContainText("Proposed");
  await shot(page, "delegate-run-detail-waiting");

  // Approve in the chat card: the status comes from the server response.
  await page.goBack();
  await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/);
  const backCard = page.locator(`[data-testid="task-card"][data-run-id="${runId}"]`);
  await backCard.getByTestId("task-approve").click();
  await expect(backCard.getByTestId("task-applied")).toBeVisible({ timeout: 60_000 });
  await expect(backCard.getByTestId("task-change")).toHaveAttribute(
    "data-changeset-status",
    "applied",
  );
  await waitForBlockText(source.id, addition);
  // The task resumes and finishes; its result appears in the card.
  await expect(backCard.getByTestId("task-status")).toHaveAttribute("data-phase", "done", {
    timeout: 90_000,
  });
  await expect(backCard.getByTestId("task-result")).toBeVisible();
  await shot(page, "task-card-applied");

  // The task page: audit trail, completed run, cited result.
  await openTaskDetails(page, runId);
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "completed", {
    timeout: 90_000,
  });
  const audited = page.getByRole("article", { name: /Follow up/ });
  await expect(audited.getByTestId("changeset-status")).toHaveText("Applied");
  await expect(audited.getByTestId("changeset-history")).toContainText("Approved");
  await expect(audited.getByTestId("changeset-history")).toContainText("Applied");
  const summary = page.getByTestId("run-summary");
  await expect(summary).toContainText("for your approval");
  await expect(summary.getByTestId("citation-chip").first()).toBeVisible();
  await expect(page.getByTestId("source-item").filter({ hasText: source.title })).toBeVisible();
  await shot(page, "delegate-run-detail-completed");

  // The page shows the change; the result's citation opens the source page.
  await audited.getByTestId("changeset-open-page").click();
  await expect(page).toHaveURL(new RegExp(`/pages/${source.id}$`));
  await expect(page.getByTestId("page-editor")).toContainText(addition, { timeout: 30_000 });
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

  await page.goto("/ask");
  const { card, runId } = await startTask(
    page,
    `Add two proposals to the ${word} page. [[agent:append ${target.id} | ${rejectText}]] [[agent:append ${target.id} | ${keepText}]]`,
  );
  await expect(card.getByTestId("task-status")).toHaveAttribute("data-phase", "review", {
    timeout: 90_000,
  });
  const changes = card.getByTestId("task-change");
  await expect(changes).toHaveCount(2, { timeout: 30_000 });
  const rejectChange = changes.filter({ hasText: rejectText });
  const keepChange = changes.filter({ hasText: keepText });
  await expect(rejectChange).toHaveCount(1);
  await expect(keepChange).toHaveCount(1);

  // Reject in the card: the proposal closes and the page is not changed.
  await rejectChange.getByTestId("task-reject").click();
  await expect(rejectChange).toHaveAttribute("data-changeset-status", "rejected", {
    timeout: 30_000,
  });
  await expect(rejectChange.getByTestId("task-change-outcome")).toContainText("Rejected");
  await expect(rejectChange.getByTestId("task-approve")).toHaveCount(0);
  expect((await getBlocks(target.id)).some((b) => b.text.includes(rejectText))).toBe(false);

  // Approve the other one.
  await keepChange.getByTestId("task-approve").click();
  await expect(keepChange.getByTestId("task-applied")).toBeVisible({ timeout: 60_000 });
  await waitForBlockText(target.id, keepText);
  await expect(card.getByTestId("task-status")).toHaveAttribute("data-phase", "done", {
    timeout: 90_000,
  });
  const conversationUrl = page.url();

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

  // Undo from the card in the conversation: its change goes, the unrelated edit stays.
  await page.goto(conversationUrl);
  const backCard = page.locator(`[data-testid="task-card"][data-run-id="${runId}"]`);
  const applied = backCard.getByTestId("task-change").filter({ hasText: keepText });
  await expect(applied).toHaveAttribute("data-changeset-status", "applied", { timeout: 30_000 });
  await applied.getByTestId("task-undo").click();
  await expect(applied).toHaveAttribute("data-changeset-status", "reverted", { timeout: 60_000 });
  await expect(applied.getByTestId("task-change-outcome")).toContainText("Undone");
  await shot(page, "task-card-undone");

  const finalBlocks = await poll(
    "the undone change to leave the projection",
    () => getBlocks(target.id),
    (blocks) => !blocks.some((b) => b.text.includes(keepText)),
  );
  const texts = finalBlocks.map((b) => b.text);
  expect(texts.some((t) => t.includes(rejectText))).toBe(false);
  expect(texts.some((t) => t.includes(`Intro ${word} line EDITED`))).toBe(true);
  expect(texts.some((t) => t.includes(`Tail ${word} line`))).toBe(true);

  // The audit trail on the changeset's own page records the undo.
  await openTaskDetails(page, runId);
  const review = page.getByRole("article", { name: new RegExp(keepText) });
  await expect(review.getByTestId("changeset-status")).toHaveText("Reverted");
  await expect(review.getByTestId("changeset-history")).toContainText("Reverted");
  await context.close();
});

test("a task with a planner failure says so in the card; Retry on the task page resumes it", async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  await page.goto("/ask");
  const { card, runId } = await startTask(
    page,
    `Update the ${word} notes page after some thought. [[agent:flaky-plan]]`,
  );
  await expect(card.getByTestId("task-status")).toHaveAttribute("data-phase", "failed", {
    timeout: 90_000,
  });
  await expect(card.getByTestId("task-status")).toContainText("Couldn't finish");

  await openTaskDetails(page, runId);
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "failed");
  await expect(page.getByTestId("run-error")).toContainText("did not return a usable plan");
  await expect(page.getByTestId("run-cancel")).toHaveCount(0);
  await page.getByTestId("run-retry").click();
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "completed", {
    timeout: 90_000,
  });
  await expect(page.getByTestId("run-error")).toHaveCount(0);
  await expect(page.getByTestId("plan-steps").getByRole("listitem")).toHaveCount(1);
  await context.close();
});

test("a task can be cancelled while it works", async ({ browser }) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  await page.goto("/ask");
  const { card, runId } = await startTask(
    page,
    `Update the ${word} notes page, taking your time. [[agent:slow]]`,
  );
  await expect(card.getByTestId("task-status")).toHaveAttribute("data-phase", "working");
  await openTaskDetails(page, runId);
  const cancel = page.getByTestId("run-cancel");
  await expect(cancel).toBeVisible();
  await cancel.click();
  await expect(runStatus(page)).toHaveAttribute("data-run-status", "cancelled", {
    timeout: 60_000,
  });
  await expect(page.getByTestId("run-cancel")).toHaveCount(0);
  await page.goBack();
  await expect(
    page.locator(`[data-testid="task-card"][data-run-id="${runId}"]`).getByTestId("task-status"),
  ).toHaveAttribute("data-phase", "stopped", { timeout: 30_000 });
  await context.close();
});
