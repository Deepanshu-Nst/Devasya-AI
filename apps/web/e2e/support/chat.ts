import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { expect, type Locator, type Page } from "@playwright/test";

/**
 * Helpers for the V0/V1 chat at /ask (features/ask/composer.tsx, message-view.tsx,
 * task-card.tsx). One composer: messages are answered, saved as a page or started as a
 * task depending on their wording (features/ask/route-message.ts).
 */

/** What the mock LLM says when nothing relevant was found (mock-llm-server.ts GENERAL_PREFIX). */
export const GENERAL_PREFIX = "Simulated general answer about";
/** The label of a general answer (features/ask/message-view.tsx GENERAL_ANSWER_LABEL). */
export const GENERAL_ANSWER_LABEL = "General answer · not from your pages";

export const composerInput = (page: Page) => page.getByTestId("composer-input");
export const answers = (page: Page) => page.getByTestId("assistant-message");
export const taskCards = (page: Page) => page.getByTestId("task-card");

export type Route = "ask" | "capture" | "task";

/**
 * Types a message and sends it with Enter. For `capture` and `task` the composer's hint
 * must say so first (data-route); for `ask` no hint may be shown.
 */
export async function sendMessage(page: Page, text: string, route: Route = "ask"): Promise<void> {
  const input = composerInput(page);
  await expect(input).toBeEnabled({ timeout: 30_000 });
  await input.fill(text);
  const hint = page.getByTestId("composer-hint");
  if (route === "ask") {
    await expect(hint).toHaveCount(0);
  } else {
    await expect(hint).toHaveAttribute("data-route", route);
  }
  await input.press("Enter");
}

/** Opens a fresh chat (the landing screen) through the sidebar. */
export async function newConversation(page: Page): Promise<void> {
  await page.getByTestId("sidebar-new-conversation").click();
  await expect(page).toHaveURL(/\/ask$/);
  await expect(page.getByTestId("ask-landing")).toBeVisible();
}

/** Starts a task from the chat and returns its card and run id. */
export async function startTask(
  page: Page,
  text: string,
): Promise<{ card: Locator; runId: string }> {
  const before = await taskCards(page).count();
  await sendMessage(page, text, "task");
  // M10: destructive wording asks for confirmation before the task starts.
  const confirm = page.getByTestId("composer-confirm");
  if (await confirm.isVisible()) await confirm.getByTestId("composer-confirm-start").click();
  const card = taskCards(page).nth(before);
  await expect(card).toBeVisible({ timeout: 30_000 });
  const runId = (await card.getAttribute("data-run-id")) ?? "";
  expect(runId).toMatch(/^[0-9a-f-]{36}$/);
  return { card, runId };
}

/** Opens the task page (/delegate/runs/<id>) with its collapsed "Details" expanded. */
export async function openTaskDetails(page: Page, runId: string): Promise<void> {
  await page.goto(`/delegate/runs/${runId}`);
  await expect(page.getByTestId("run-detail")).toBeVisible({ timeout: 30_000 });
  const details = page.getByTestId("run-details");
  if ((await details.getAttribute("open")) === null) {
    await details.locator("summary").click();
  }
  await expect(details).toHaveAttribute("open", "");
}

export const runStatus = (page: Page) =>
  page.getByTestId("run-detail").getByTestId("run-status").first();

const shotsDir = process.env.E2E_SCREENSHOTS_DIR;
/** Full-page screenshot when E2E_SCREENSHOTS_DIR is set; a no-op otherwise. */
export async function shot(page: Page, name: string): Promise<void> {
  if (!shotsDir) return;
  mkdirSync(shotsDir, { recursive: true });
  await page.screenshot({ path: join(shotsDir, `${name}.png`), fullPage: true });
}
