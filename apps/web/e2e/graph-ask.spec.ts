import { expect, test } from "@playwright/test";

import { apiJson, apiSession } from "./support/api";
import { newSignedInSession } from "./support/auth";
import { answers, sendMessage } from "./support/chat";
import { waitForGraphExtracted } from "./support/graph";
import { createIndexedPage, uniqueWord } from "./support/knowledge";

// M7 GraphRAG in Ask. Real: UI, API (retrieval + graph context), worker extraction, SSE.
// SIMULATED: the LLM that writes the answer (e2e/support/mock-llm-server.ts).
//
// V0/V1: the chat no longer offers a "Use knowledge graph" option; the server default
// (GRAPH_RAG_ENABLED) applies and graph context is not shown next to workspace answers.
// The chat part checks that the client sends no use_graph and still gets a cited answer;
// the use_graph contract is checked on the API directly (non-streaming JSON response).

interface AskJson {
  conversation_id: string;
  assistant_message: { status: string; citations: { page_id?: string }[] };
  graph: {
    used: boolean;
    entities: { name: string }[];
    facts: { source: string; target: string; status: string }[];
  } | null;
}

test("graph-aware Ask: the chat uses the server default; the API honours use_graph", async ({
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

  // Chat: no graph option, no use_graph in the request, a cited workspace answer.
  await page.goto("/ask");
  await expect(page.getByTestId("ask-landing")).toBeVisible();
  await expect(page.getByText("Use knowledge graph")).toHaveCount(0);
  await expect(page.getByTestId("ask-use-graph")).toHaveCount(0);
  const request = page.waitForRequest(
    (r) => r.method() === "POST" && new URL(r.url()).pathname.endsWith("/ask"),
  );
  await sendMessage(page, `Who works on Project ${project}?`);
  const body = (await request).postDataJSON() as Record<string, unknown>;
  expect(body).not.toHaveProperty("use_graph");
  const answer = answers(page).first();
  await expect(answer).toHaveAttribute("data-status", "completed", { timeout: 120_000 });
  await expect(answer).toHaveAttribute("data-answer-mode", "workspace");
  await expect(
    answer.getByTestId("source-item").filter({ hasText: source.title }).first(),
  ).toBeVisible();

  // API: use_graph=true returns labelled graph context; facts are never citations.
  const { token, workspaceId } = await apiSession(page);
  const withGraph = await apiJson(token, "POST", `/workspaces/${workspaceId}/ask`, {
    question: `Who works on Project ${project}?`,
    use_graph: true,
  });
  expect(withGraph.status).toBe(200);
  const graphAnswer = withGraph.json as AskJson;
  expect(graphAnswer.assistant_message.status).toBe("completed");
  expect(graphAnswer.graph).not.toBeNull();
  expect(graphAnswer.graph!.entities.some((e) => e.name.includes(project))).toBe(true);
  expect(graphAnswer.graph!.facts.length).toBeGreaterThan(0);
  for (const fact of graphAnswer.graph!.facts) {
    expect(fact.status).toMatch(/^(confirmed|inferred|rejected|deleted)$/);
  }
  expect(graphAnswer.assistant_message.citations.length).toBeGreaterThan(0);

  // use_graph=false: no graph context.
  const withoutGraph = await apiJson(token, "POST", `/workspaces/${workspaceId}/ask`, {
    question: `What does Project ${project} depend on?`,
    use_graph: false,
  });
  expect(withoutGraph.status).toBe(200);
  expect((withoutGraph.json as AskJson).graph).toBeNull();
  await context.close();
});
