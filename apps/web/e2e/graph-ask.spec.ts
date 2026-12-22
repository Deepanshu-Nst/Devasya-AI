import { expect, test } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { waitForGraphExtracted } from "./support/graph";
import { createIndexedPage, uniqueWord } from "./support/knowledge";

// M7 GraphRAG in Ask. Real: UI, API (retrieval + graph context), worker extraction, SSE.
// SIMULATED: the LLM that writes the answer (e2e/support/mock-llm-server.ts).

test("graph-aware Ask: the toggle sends use_graph and the answer shows labelled graph context", async ({
  browser,
}) => {
  test.setTimeout(240_000);
  const { context, page } = await newSignedInSession(browser, "a");
  const word = uniqueWord();
  const project = `Orion${word}`;
  const source = await createIndexedPage(page, "Graph Ask source", [
    `# Project ${project}`,
    `Ana Ortiz works on Project ${project}.`,
    `Project ${project} depends on the Vega${word} platform.`,
  ]);
  await waitForGraphExtracted(source.id);

  await page.goto("/ask");
  await expect(page.getByRole("heading", { name: "Ask your workspace" })).toBeVisible();
  await page.getByText("Options", { exact: true }).click();
  const toggle = page.getByTestId("ask-use-graph");
  await expect(toggle).not.toBeChecked();
  await toggle.check();

  const request = page.waitForRequest(
    (r) => r.method() === "POST" && new URL(r.url()).pathname.endsWith("/ask"),
  );
  const box = page.getByRole("textbox", { name: "Your question" });
  await box.fill(`Who works on Project ${project}?`);
  await box.press("Enter");
  expect((await request).postDataJSON()).toMatchObject({ use_graph: true });

  const answer = page.getByTestId("assistant-message").first();
  await expect(answer).toHaveAttribute("data-status", "completed", { timeout: 120_000 });

  // The graph context panel: collapsed, then lists entities and labelled facts.
  const panel = answer.getByTestId("graph-context");
  await expect(panel).toBeVisible();
  await expect(panel).toContainText("Knowledge graph context");
  await panel.getByText("Knowledge graph context").click();
  await expect(panel.getByTestId("graph-entities")).toContainText(project);
  const facts = panel.getByTestId("graph-fact");
  await expect(facts.first()).toBeVisible();
  for (const fact of await facts.all()) {
    await expect(fact).toHaveAttribute(
      "data-fact-status",
      /^(confirmed|inferred|rejected|deleted)$/,
    );
    await expect(fact).toContainText(/Confirmed|Inferred|Rejected|Removed/);
  }

  // Citations stay the block citations of M3: they point at the source page.
  await expect(
    answer.getByTestId("source-item").filter({ hasText: source.title }).first(),
  ).toBeVisible();

  // Turning the toggle off sends use_graph=false.
  await toggle.uncheck();
  const second = page.waitForRequest(
    (r) => r.method() === "POST" && new URL(r.url()).pathname.endsWith("/ask"),
  );
  await box.fill(`What does Project ${project} depend on?`);
  await box.press("Enter");
  expect((await second).postDataJSON()).toMatchObject({ use_graph: false });
  await expect(page.getByTestId("assistant-message").nth(1)).toHaveAttribute(
    "data-status",
    "completed",
    { timeout: 120_000 },
  );
  await expect(
    page.getByTestId("assistant-message").nth(1).getByTestId("graph-context"),
  ).toHaveCount(0);
  await context.close();
});
