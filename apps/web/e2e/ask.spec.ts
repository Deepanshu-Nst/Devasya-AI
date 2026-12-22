import { expect, test, type Page } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { getBlocks } from "./support/db";
import { createIndexedPage, uniqueWord } from "./support/knowledge";

// Scenario D. Real: UI, API, SSE, retrieval (embeddings + reranker), worker, collab,
// PostgreSQL. SIMULATED: the LLM (e2e/support/mock-llm-server.ts on :54330), which builds
// its answer from the evidence it is given and cites it as [S1], [S2].

async function ask(page: Page, question: string): Promise<void> {
  const box = page.getByRole("textbox", { name: "Your question" });
  await box.fill(question);
  await box.press("Enter");
}

const answers = (page: Page) => page.getByTestId("assistant-message");

test("D1: ask, stream, validated citation chips, open the exact block, back, reload (MOCK LLM)", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const source = await createIndexedPage(page, "Ask source", [
    `# Vacation policy ${word}`,
    `The ${word} policy grants employees twenty-five vacation days every year.`,
    `Unrelated: the office plants are watered on Mondays ${word}.`,
  ]);
  const blocks = await getBlocks(source.id);
  const target = blocks.find((b) => b.text.includes("twenty-five"))!;

  await page.goto("/ask");
  await expect(page.getByRole("heading", { name: "Ask your workspace" })).toBeVisible();
  await ask(page, `How many vacation days does the ${word} policy grant?`);

  // The question appears at once; the URL moves to the new conversation while streaming.
  await expect(page.getByTestId("user-message").first()).toContainText("vacation days");
  await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/, { timeout: 30_000 });
  const conversationUrl = page.url();

  const answer = answers(page).first();
  await expect(answer).toContainText("twenty-five vacation days", { timeout: 120_000 });
  await expect(answer).toHaveAttribute("data-status", "completed");

  // Validated citation chips + source list entry for the source page.
  const chip = answer.getByTestId("citation-chip").filter({ hasText: /^S\d$/ }).first();
  await expect(chip).toBeVisible();
  const sources = answer.getByTestId("source-item").filter({ hasText: source.title });
  await expect(sources.first()).toBeVisible();
  // The preview card shows the heading path and excerpt (hover/focus).
  const sourceChip = answer
    .locator(`[data-testid="citation-chip"][aria-label*="${source.title}"]`)
    .first();
  await sourceChip.focus();
  await expect(
    answer.getByRole("tooltip").filter({ hasText: "twenty-five" }).first(),
  ).toBeVisible();

  // Click the citation: the exact page opens and the exact block is highlighted.
  await sourceChip.click();
  await expect(page).toHaveURL(
    new RegExp(`/pages/${source.id}\\?workspace=[0-9a-f-]{36}&block=.+&conversation=`),
  );
  expect(page.url()).toContain(`block=${encodeURIComponent(target.source_block_id)}`);
  const focused = page.locator('[data-block-focus="true"]').first();
  await expect(focused).toContainText("twenty-five vacation days", { timeout: 30_000 });
  await expect(focused).not.toContainText("office plants");

  // Back to the conversation, then reload: history persists with citations.
  await page.getByTestId("back-to-conversation").click();
  await expect(page).toHaveURL(conversationUrl);
  await expect(answers(page).first()).toContainText("twenty-five vacation days");
  await page.reload();
  await expect(answers(page).first()).toContainText("twenty-five vacation days", {
    timeout: 30_000,
  });
  await expect(answers(page).first().getByTestId("citation-chip").first()).toBeVisible();
  await expect(page.getByTestId("user-message").first()).toContainText("vacation days");

  // The conversation is listed; a follow-up stays in the same conversation.
  await expect(
    page.getByRole("navigation", { name: "Conversations" }).getByRole("link").first(),
  ).toBeVisible();
  await ask(page, `And how often are the plants watered? ${word}`);
  await expect(answers(page)).toHaveCount(2, { timeout: 120_000 });
  await expect(page).toHaveURL(conversationUrl);
  await expect(page.getByTestId("user-message")).toHaveCount(2);

  // Delete the conversation.
  const nav = page.getByRole("navigation", { name: "Conversations" });
  await nav
    .getByRole("button", { name: /Delete conversation/ })
    .first()
    .click({ force: true });
  await nav.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page).toHaveURL(/\/ask$/);
  await page.goto(conversationUrl);
  await expect(page.getByRole("heading", { name: "Conversation not found" })).toBeVisible();
  await context.close();
});

test("D2: Stop cancels a slow answer and keeps the partial text as stopped (MOCK LLM)", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  await createIndexedPage(page, "Slow source", [
    `# Slow ${word}`,
    `The ${word} archive keeps records for seven years and then destroys them securely afterwards.`,
  ]);
  await page.goto("/ask");
  await ask(page, `How long does the ${word} archive keep records? [[mock:slow]]`);
  await expect(page.getByTestId("streaming-answer")).toBeVisible({ timeout: 30_000 });
  // Stop only once the server accepted the question and started generating.
  await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/, { timeout: 30_000 });
  await expect(page.getByTestId("ask-stage")).toHaveAttribute("data-stage", "generating", {
    timeout: 90_000,
  });
  await page.getByTestId("ask-stop").click();
  await expect(page.getByTestId("ask-stop")).toHaveCount(0);
  await expect(answers(page).first()).toHaveAttribute("data-status", "cancelled", {
    timeout: 30_000,
  });
  await expect(page.getByText("Stopped before the answer finished.")).toBeVisible();
  // Never presented as a completed, cited answer.
  await expect(answers(page).first().getByTestId("citation-chip")).toHaveCount(0);
  // Asking again works afterwards.
  await expect(page.getByTestId("ask-send")).toBeVisible();
  await context.close();
});

test("D3: an LLM failure shows an error with retry (MOCK LLM returns 500)", async ({ browser }) => {
  test.setTimeout(120_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  await createIndexedPage(page, "Error source", [
    `# Err ${word}`,
    `The ${word} gate opens at dawn.`,
  ]);
  await page.goto("/ask");
  await ask(page, `When does the ${word} gate open? [[mock:error]]`);
  await expect(page.getByTestId("ask-error")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  await context.close();
});
