import { expect, test } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { answers, sendMessage } from "./support/chat";
import { getBlocks } from "./support/db";
import { createIndexedPage, uniqueWord } from "./support/knowledge";

// Scenario D, in the V0/V1 chat. Real: UI, API, SSE, retrieval (embeddings + reranker),
// worker, collab, PostgreSQL. SIMULATED: the LLM (e2e/support/mock-llm-server.ts on :54330),
// which builds its answer from the evidence it is given and cites it as [S1], [S2], and
// gives a "Simulated general answer about …" when nothing relevant was found (safety.spec E1).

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
  await expect(page.getByTestId("ask-landing")).toBeVisible();
  await sendMessage(page, `How many vacation days does the ${word} policy grant?`);

  // The question appears at once; the URL moves to the new conversation while streaming.
  await expect(page.getByTestId("user-message").first()).toContainText("vacation days");
  await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/, { timeout: 30_000 });
  const conversationUrl = page.url();
  const conversationId = new URL(conversationUrl).pathname.split("/").pop() ?? "";

  const answer = answers(page).first();
  await expect(answer).toContainText("twenty-five vacation days", { timeout: 120_000 });
  await expect(answer).toHaveAttribute("data-status", "completed");
  // A workspace answer: sources shown, no "general answer" label.
  await expect(answer).toHaveAttribute("data-answer-mode", "workspace");
  await expect(answer.getByTestId("general-answer-label")).toHaveCount(0);

  // Validated citation chips + the "From your pages" row with the source page.
  const chip = answer.getByTestId("citation-chip").filter({ hasText: /^S\d$/ }).first();
  await expect(chip).toBeVisible();
  const sources = answer.getByTestId("answer-sources");
  await expect(sources.getByTestId("source-item").filter({ hasText: source.title })).toBeVisible();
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

  // The conversation is listed in the sidebar ("Recent"); a follow-up stays in it.
  const recent = page.getByRole("navigation", { name: "Recent conversations" });
  const recentLink = recent.locator(`a[href="/ask/${conversationId}"]`);
  await expect(recentLink).toBeVisible();
  await expect(recentLink).toHaveAttribute("aria-current", "page");
  await sendMessage(page, `And how often are the plants watered? ${word}`);
  await expect(answers(page)).toHaveCount(2, { timeout: 120_000 });
  await expect(page).toHaveURL(conversationUrl);
  await expect(page.getByTestId("user-message")).toHaveCount(2);

  // Delete the conversation from the Conversations page.
  await page.getByTestId("nav-conversations").click();
  await expect(page).toHaveURL(/\/conversations$/);
  const row = page
    .getByTestId("conversation-row")
    .filter({ has: page.locator(`a[href="/ask/${conversationId}"]`) });
  await expect(row).toHaveCount(1);
  await row.getByTestId("conversation-delete").click();
  const dialog = page.getByTestId("conversation-delete-dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByTestId("conversation-delete-confirm").click();
  await expect(dialog).toBeHidden();
  await expect(row).toHaveCount(0);
  await expect(recentLink).toHaveCount(0);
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
  await sendMessage(page, `How long does the ${word} archive keep records? [[mock:slow]]`);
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
  await sendMessage(page, `When does the ${word} gate open? [[mock:error]]`);
  await expect(page.getByTestId("ask-error")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  await context.close();
});
