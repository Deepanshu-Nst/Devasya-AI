import { chromium, expect, test } from "@playwright/test";

import { newSignedInSession, uniqueTitle } from "./support/auth";
import {
  answers,
  composerInput,
  GENERAL_ANSWER_LABEL,
  GENERAL_PREFIX,
  newConversation,
  sendMessage,
  shot,
  startTask,
} from "./support/chat";
import { getBlocks } from "./support/db";
import { expectSynced, uniqueWord } from "./support/knowledge";
import {
  accessTokenOf,
  expectVoiceReleased,
  fakeMicArgs,
  installVoiceProbe,
  voiceProbe,
} from "./support/voice-audio";
import { poll, waitForBlockText, waitForIndexed } from "./support/worker";

/**
 * V0/V1 journeys (docs/milestones/V0_V1_PRODUCT_SIMPLIFICATION_PLAN.md, section 7): talk to
 * Devasya, give it context, ask it to do things, review what it changes.
 *
 * Real: web app (production build), API, Postgres (isolated `devasya_e2e`), Redis DB 1,
 * collab document service and projection, outbox worker, local embeddings + reranker, the
 * agent worker, changeset apply/undo, local voice providers (journey 11).
 * SIMULATED: sign-in (mock Supabase Auth, no Google) and the LLM (mock OpenAI-compatible
 * server: with evidence it echoes and cites it, without evidence it gives a
 * "Simulated general answer about …"; tasks follow `[[agent:...]]` directives). Nothing
 * here measures answer or agent quality.
 *
 * Journeys 1–10 and 12 run as ONE first-time user ("e", whose workspace no other spec
 * touches), in order: journey 1 needs an empty workspace, later journeys use what earlier
 * ones created. Set E2E_SCREENSHOTS_DIR to capture a screenshot per journey.
 */

const MAIN_NAV = ["Home", "Conversations", "Pages", "Search"] as const;
const JARGON =
  /\bM[1-9]\b|Coming in|Planned for|coming soon|\bagents?\b|\bMCP\b|\bRAG\b|retrieval|embedding|rerank|workflow|orchestration|Responsible AI|\bLLM\b/i;

test("journeys 1–10 and 12: a first-time user talks, saves, writes, asks, delegates, reviews, undoes and searches", async ({
  browser,
}) => {
  test.setTimeout(480_000);
  const { context, page } = await newSignedInSession(browser, "e", "/sign-in");
  const word = uniqueWord("vv");
  const note = `Atlas ${word} launch moves to 14 March. Maya Chen owns the plan.`;
  // A second unique word for the written page, so the workspace question in 5–6 can only
  // match that page (the captured note also contains `word`).
  const topic = uniqueWord("pg");
  let capturePageId = "";
  let pageId = "";
  let title = "";

  await test.step("1: a new user lands on the chat", async () => {
    await expect(page).toHaveURL(/\/ask$/);
    const landing = page.getByTestId("ask-landing");
    await expect(landing).toBeVisible();
    await expect(page.getByTestId("ask-greeting")).toHaveText(
      /^(Hello|Good (morning|afternoon|evening))(, Erin)?$/,
    );
    await expect(composerInput(page)).toBeVisible();
    await expect(page.getByTestId("ask-send")).toBeVisible();
    await expect(page.getByTestId("composer-attach")).toBeVisible();
    await expect(page.getByTestId("composer-mic")).toBeVisible();
    await expect(page.getByTestId("starter-suggestion")).toHaveCount(4);
    // One composer, no mode selector.
    await expect(page.getByTestId("chat-composer")).toHaveCount(1);
    await expect(page.getByRole("group", { name: "What should Devasya do?" })).toHaveCount(0);

    // The sidebar: exactly Home, Conversations, Pages, Search (+ Settings at the bottom).
    const primary = page.getByRole("navigation", { name: "Primary" });
    const links = primary.getByRole("link");
    await expect(links).toHaveCount(MAIN_NAV.length);
    for (const [index, name] of MAIN_NAV.entries()) {
      await expect(links.nth(index)).toHaveAccessibleName(name);
    }
    await expect(page.getByTestId("nav-review")).toHaveCount(0);
    await expect(page.getByTestId("nav-settings")).toBeVisible();
    await expect(page.getByTestId("recent-conversations")).toHaveCount(0);
    await expect(page.getByTestId("pending-review")).toHaveCount(0);
    await expect(page.getByRole("main")).not.toContainText(JARGON);

    // A starter prompt fills the composer; nothing is sent.
    await page.getByTestId("starter-suggestion").filter({ hasText: "Save a note" }).click();
    await expect(composerInput(page)).toHaveValue("Save: ");
    await expect(composerInput(page)).toBeFocused();
    await composerInput(page).fill("");
    await expect(page).toHaveURL(/\/ask$/);
    await shot(page, "v0v1-01-landing");
  });

  await test.step("2: a general question in an empty workspace gets a real, labelled answer", async () => {
    await sendMessage(page, "What is reinforcement learning?");
    await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/, { timeout: 30_000 });
    const answer = answers(page).first();
    await expect(answer).toHaveAttribute("data-status", "completed", { timeout: 120_000 });
    await expect(answer).toHaveAttribute("data-answer-mode", "general");
    await expect(answer).toContainText(`${GENERAL_PREFIX} What is reinforcement learning`);
    await expect(answer.getByTestId("general-answer-label")).toHaveText(GENERAL_ANSWER_LABEL);
    await expect(answer.getByTestId("answer-sources")).toHaveCount(0);
    await expect(answer.getByTestId("citation-chip")).toHaveCount(0);
    await expect(answer).not.toContainText(/does not contain enough information/i);
    // The conversation now shows in the sidebar.
    await expect(page.getByTestId("recent-conversation")).toHaveCount(1);
    await shot(page, "v0v1-02-general-answer");

    // "Save this as a page" saves the last answer (not the literal words).
    await sendMessage(page, "Save this as a page", "capture");
    const saved = page.getByTestId("action-capture").last();
    await expect(saved).toBeVisible({ timeout: 30_000 });
    await expect(saved).toContainText(GENERAL_PREFIX);
    await expect(saved).not.toContainText("Save this as a page");
  });

  await test.step("3: capture by typing “Save: …” creates a page that shows up in Pages", async () => {
    await sendMessage(page, `Save: ${note}`, "capture");
    const row = page.getByTestId("action-capture").filter({ hasText: `Atlas ${word}` });
    await expect(row).toBeVisible({ timeout: 30_000 });
    await expect(row).toContainText("Saved as a page");
    const href = (await row.getByTestId("action-open-page").getAttribute("href")) ?? "";
    expect(href).toMatch(/^\/pages\/[0-9a-f-]{36}$/);
    capturePageId = href.split("/").pop() ?? "";
    // The user's words and the action are both in the thread (and in history).
    await expect(page.getByTestId("user-message").filter({ hasText: note })).toBeVisible();
    await shot(page, "v0v1-03-captured");

    // Without a reload: Pages and its tree list the new page.
    await page.getByTestId("nav-pages").click();
    await expect(page).toHaveURL(/\/pages$/);
    await expect(
      page.getByRole("list", { name: "Top-level pages" }).locator(`a[href="${href}"]`),
    ).toBeVisible();
    await expect(
      page
        .getByTestId("pages-tree-panel")
        .getByRole("tree", { name: "Pages" })
        .getByRole("treeitem", { name: new RegExp(`Atlas ${word}`) }),
    ).toBeVisible();
    await page.getByRole("list", { name: "Top-level pages" }).locator(`a[href="${href}"]`).click();
    await expect(page).toHaveURL(new RegExp(`/pages/${capturePageId}$`));
    await expect(page.getByTestId("page-editor")).toContainText(note, { timeout: 30_000 });
  });

  await test.step("4: create and edit a page; the title persists after a reload", async () => {
    await page.getByTestId("nav-pages").click();
    await expect(page).toHaveURL(/\/pages$/);
    await page.getByRole("main").getByRole("button", { name: "New page" }).first().click();
    await page.waitForURL(
      (url) =>
        /^\/pages\/[0-9a-f-]{36}$/.test(url.pathname) && !url.pathname.endsWith(capturePageId),
    );
    pageId = new URL(page.url()).pathname.split("/").pop() ?? "";
    title = uniqueTitle(`Decisions ${word}`);
    await page.getByRole("textbox", { name: "Page title" }).fill(title);
    await expect(
      page.getByTestId("title-save-status").filter({ hasText: /^Saved$/ }),
    ).toBeVisible();
    const editable = page.getByTestId("page-editor").locator('[contenteditable="true"]').first();
    await editable.click();
    await page.keyboard.type(`We chose Postgres for ${topic} because it has row level security.`);
    await expectSynced(page);
    await page.reload();
    await expect(page.getByRole("textbox", { name: "Page title" })).toHaveValue(title, {
      timeout: 30_000,
    });
    await expect(page.getByTestId("page-editor")).toContainText("row level security", {
      timeout: 30_000,
    });
    await shot(page, "v0v1-04-page");
  });

  await test.step("5–6: a workspace question is answered from the page, with a source link", async () => {
    // As a user would a few seconds later: projection and indexing have caught up.
    await waitForBlockText(pageId, "row level security", 150_000);
    await waitForIndexed(pageId);
    await newConversation(page);
    await sendMessage(page, `Why did we choose Postgres for ${topic}?`);
    const answer = answers(page).first();
    await expect(answer).toHaveAttribute("data-status", "completed", { timeout: 120_000 });
    await expect(answer).toHaveAttribute("data-answer-mode", "workspace");
    await expect(answer).toContainText("row level security");
    await expect(answer.getByTestId("general-answer-label")).toHaveCount(0);
    await expect(answer.getByTestId("citation-chip").first()).toBeVisible();
    const source = answer
      .getByTestId("answer-sources")
      .getByTestId("source-item")
      .filter({ hasText: title });
    await expect(source).toBeVisible();
    await shot(page, "v0v1-05-workspace-answer");
    await source.getByRole("link").click();
    await expect(page).toHaveURL(new RegExp(`/pages/${pageId}\\?`));
    await page.getByTestId("back-to-conversation").click();
    await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/);
  });

  await test.step("7–8: a question the workspace doesn't cover is answered, labelled general", async () => {
    await newConversation(page);
    await sendMessage(page, "What is our policy on quarterly lunar expeditions?");
    const answer = answers(page).first();
    await expect(answer).toHaveAttribute("data-status", "completed", { timeout: 120_000 });
    await expect(answer).toHaveAttribute("data-answer-mode", "general");
    await expect(answer).toContainText(GENERAL_PREFIX);
    await expect(answer.getByTestId("general-answer-label")).toHaveText(GENERAL_ANSWER_LABEL);
    await expect(answer.getByTestId("answer-sources")).toHaveCount(0);
    await expect(answer.getByTestId("source-item")).toHaveCount(0);
    await expect(answer.getByTestId("citation-chip")).toHaveCount(0);
    await shot(page, "v0v1-07-general-not-in-workspace");
  });

  const addition = `Confirm the ${word} venue`;
  let runId = "";
  await test.step("9: “Update the … page” starts a task with a card in the thread", async () => {
    await newConversation(page);
    const started = await startTask(
      page,
      `Update the ${title} page with a follow-up. [[agent:append ${pageId} | - [ ] ${addition}]]`,
    );
    runId = started.runId;
    const card = started.card;
    await expect(card.getByTestId("task-status")).toHaveAttribute("data-phase", "review", {
      timeout: 90_000,
    });
    await expect(card.getByTestId("task-status")).toContainText("Waiting for your review");
    const change = card.getByTestId("task-change").first();
    await expect(change.locator('[data-diff-kind="added"]').first()).toContainText(addition);
    await expect(card.getByTestId("task-details")).toHaveAttribute(
      "href",
      `/delegate/runs/${runId}`,
    );
    // Nothing changes before the explicit approval; the sidebar says a change waits.
    expect((await getBlocks(pageId)).some((b) => b.text.includes(addition))).toBe(false);
    await expect(page.getByTestId("nav-badge-review")).toHaveText("1");
    await shot(page, "v0v1-09-task-card");
  });

  await test.step("10: approve in the card changes the page; undo restores it", async () => {
    const card = page.locator(`[data-testid="task-card"][data-run-id="${runId}"]`);
    const change = card.getByTestId("task-change").first();
    await change.getByTestId("task-approve").click();
    await expect(change.getByTestId("task-applied")).toBeVisible({ timeout: 60_000 });
    await waitForBlockText(pageId, addition);
    await expect(page.getByTestId("nav-review")).toHaveCount(0, { timeout: 30_000 });
    await expect(card.getByTestId("task-status")).toHaveAttribute("data-phase", "done", {
      timeout: 90_000,
    });
    await shot(page, "v0v1-10-approved");

    await change.getByTestId("task-undo").click();
    await expect(change).toHaveAttribute("data-changeset-status", "reverted", {
      timeout: 60_000,
    });
    await expect(change.getByTestId("task-change-outcome")).toContainText("Undone");
    await expect(card.getByTestId("task-decided")).toContainText("Change undone");
    await poll(
      "the undone change to leave the projection",
      () => getBlocks(pageId),
      (blocks) => !blocks.some((b) => b.text.includes(addition)),
    );
    await shot(page, "v0v1-10-undone");
    await page.goto(`/pages/${pageId}`);
    await expect(page.getByTestId("page-editor")).toContainText("row level security", {
      timeout: 30_000,
    });
    await expect(page.getByTestId("page-editor")).not.toContainText(addition);
  });

  await test.step("12: search finds the captured text and opens the page", async () => {
    await waitForBlockText(capturePageId, `Atlas ${word}`, 150_000);
    await waitForIndexed(capturePageId);
    await page.getByTestId("nav-search").click();
    await expect(page).toHaveURL(/\/search$/);
    await page.getByRole("radio", { name: "Exact words" }).check({ force: true });
    await page.getByRole("searchbox", { name: "Search your workspace" }).fill(word);
    await page.getByRole("button", { name: "Search", exact: true }).click();
    const result = page.getByTestId("search-result").filter({ hasText: "Maya Chen" }).first();
    await expect(result).toBeVisible({ timeout: 30_000 });
    await shot(page, "v0v1-12-search");
    await result.getByRole("link").first().click();
    await expect(page).toHaveURL(new RegExp(`/pages/${capturePageId}`));
    await expect(page.getByTestId("page-editor")).toContainText(note, { timeout: 30_000 });
  });

  // Everything the user did is in their conversations.
  await page.getByTestId("nav-conversations").click();
  await expect(page.getByTestId("conversation-row")).toHaveCount(4);
  await context.close();
});

test("journey 11: voice through the composer mic, in the same conversation", async () => {
  test.setTimeout(240_000);
  // Chromium's fake microphone plays a REAL speech WAV ("…lighthouse lantern…").
  const voiceBrowser = await chromium.launch({ args: fakeMicArgs("ask-lantern.wav") });
  try {
    const { context, page } = await newSignedInSession(voiceBrowser, "a");
    await installVoiceProbe(page);
    await page.goto("/ask");
    const micButton = page.getByTestId("composer-mic");
    await expect
      .poll(async () => micButton.getAttribute("aria-label"), { timeout: 60_000 })
      .not.toBe("Checking whether voice is available…");
    if ((await micButton.getAttribute("aria-label")) !== "Talk to Devasya") {
      // The mic explains why and does nothing else.
      await expect(micButton).toHaveAttribute("aria-disabled", "true");
      expect((await voiceProbe(page)).getUserMediaCalls).toBe(0);
      await context.close();
      test.skip(
        true,
        "Voice is not set up on this API (speech extra or cached models missing): NOT VERIFIED",
      );
      return;
    }

    // Start with a typed question, then continue the same conversation by voice.
    await sendMessage(page, "What is reinforcement learning?");
    await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/, { timeout: 30_000 });
    const conversationUrl = page.url();
    await expect(answers(page).first()).toHaveAttribute("data-status", "completed", {
      timeout: 120_000,
    });

    await micButton.click();
    const bar = page.getByTestId("voice-bar");
    await expect(bar).toBeVisible();
    await expect(page.getByTestId("mic-indicator")).toHaveAttribute("data-state", "listening", {
      timeout: 60_000,
    });
    await shot(page, "v0v1-11-voice-listening");
    await expect(
      page
        .getByTestId("user-message")
        .filter({ hasText: /lighthouse|lantern/i })
        .first(),
    ).toBeVisible({ timeout: 180_000 });
    await expect(answers(page)).toHaveCount(2, { timeout: 120_000 });
    await expect(answers(page).nth(1)).toHaveAttribute("data-status", "completed", {
      timeout: 120_000,
    });
    expect(page.url()).toBe(conversationUrl);
    await shot(page, "v0v1-11-voice-turn");
    await page.getByTestId("voice-end").click();
    await expect(bar).toHaveCount(0);
    await expectVoiceReleased(page);

    // The voice turn is stored in the same conversation.
    await page.reload();
    await expect(page.getByTestId("user-message")).toHaveCount(2, { timeout: 30_000 });
    await expect(page.getByTestId("user-message").nth(1)).toContainText(/lighthouse|lantern/i);
    await context.close();
  } finally {
    await voiceBrowser.close();
  }
});

test("journey 11b: a spoken “Remember that …” saves a page, like the typed message", async () => {
  test.setTimeout(240_000);
  // REAL speech (Kokoro-synthesized WAV): "Remember that the harbor bell is rung at noon."
  const voiceBrowser = await chromium.launch({ args: fakeMicArgs("save-note.wav") });
  try {
    const { context, page } = await newSignedInSession(voiceBrowser, "a");
    await installVoiceProbe(page);
    await page.goto("/ask");
    const micButton = page.getByTestId("composer-mic");
    await expect
      .poll(async () => micButton.getAttribute("aria-label"), { timeout: 60_000 })
      .not.toBe("Checking whether voice is available…");
    if ((await micButton.getAttribute("aria-label")) !== "Talk to Devasya") {
      await context.close();
      test.skip(true, "Voice is not set up on this API: NOT VERIFIED");
      return;
    }
    await micButton.click();
    await expect(page.getByTestId("voice-bar")).toBeVisible();
    // M10: a spoken save waits for confirmation and shows what was heard, editable.
    const confirm = page.getByTestId("voice-confirm");
    await expect(confirm).toHaveAttribute("data-route", "capture", { timeout: 180_000 });
    await expect(confirm.getByTestId("voice-confirm-heard")).toContainText(/harbor bell/i);
    await shot(page, "v0v1-11b-voice-confirm");
    await confirm.getByTestId("voice-confirm-run").click();
    // Same route as typing it: a "Saved as a page" row in a new conversation, no answer.
    const saved = page.getByTestId("action-capture").filter({ hasText: /harbor bell/i });
    await expect(saved).toContainText("Saved as a page", { timeout: 60_000 });
    // Nothing was corrected, so no "Heard: …" line.
    await expect(page.getByTestId("user-message-heard")).toHaveCount(0);
    await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/, { timeout: 30_000 });
    // The spoken confirmation is a fixed sentence, played as audio.
    await expect
      .poll(async () => (await voiceProbe(page)).scheduledBuffers, { timeout: 60_000 })
      .toBeGreaterThan(0);
    expect((await voiceProbe(page)).sentTypes).toContain("turn.ack");
    await expect(answers(page)).toHaveCount(0);
    await shot(page, "v0v1-11b-voice-saved");
    await page.getByTestId("voice-end").click();
    await expectVoiceReleased(page);
    const href = (await saved.getByTestId("action-open-page").getAttribute("href")) ?? "";
    expect(href).toMatch(/^\/pages\/[0-9a-f-]{36}$/);
    await context.close();
  } finally {
    await voiceBrowser.close();
  }
});

test("attaching a Markdown file in the composer saves it as a page", async ({ browser }) => {
  // "b" already has pages from other specs; this does not depend on an empty workspace.
  const { context, page } = await newSignedInSession(browser, "b", "/ask");
  const word = uniqueWord("imp");
  await expect(page.getByTestId("composer-attach")).toBeEnabled();
  await page.getByTestId("composer-file").setInputFiles({
    name: `meeting-${word}.md`,
    mimeType: "text/markdown",
    buffer: Buffer.from(`# Meeting ${word}\n\n- Decision: ship on Friday\n`),
  });
  const saved = page.getByTestId("action-capture").filter({ hasText: `meeting-${word}` });
  await expect(saved).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("user-message").last()).toContainText(
    `Attached meeting-${word}.md`,
  );
  await saved.getByTestId("action-open-page").click();
  await expect(page).toHaveURL(/\/pages\/[0-9a-f-]{36}$/);
  await expect(page.getByTestId("page-editor")).toContainText("ship on Friday", {
    timeout: 30_000,
  });
  await context.close();
});

/** A one-page PDF with real text objects (Helvetica), xref offsets computed. */
function textPdf(lines: string[]): Buffer {
  const content = `BT /F1 14 Tf 72 720 Td ${lines
    .map((l, i) => `${i ? "0 -20 Td " : ""}(${l.replace(/[()\\]/g, "")}) Tj`)
    .join(" ")} ET`;
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
    `<< /Length ${content.length} >>\nstream\n${content}\nendstream`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  let out = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((body, i) => {
    offsets.push(out.length);
    out += `${i + 1} 0 obj\n${body}\nendobj\n`;
  });
  const xref = out.length;
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const offset of offsets) out += `${String(offset).padStart(10, "0")} 00000 n \n`;
  out += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(out, "latin1");
}

test("attaching a PDF in the composer saves its text as a page", async ({ browser }) => {
  const { context, page } = await newSignedInSession(browser, "b", "/ask");
  const word = uniqueWord("pdf");
  await expect(page.getByTestId("composer-attach")).toBeEnabled();
  await page.getByTestId("composer-file").setInputFiles({
    name: `report-${word}.pdf`,
    mimeType: "application/pdf",
    buffer: textPdf([`Quarterly report ${word}`, "Revenue grew in the north region."]),
  });
  const saved = page.getByTestId("action-capture").filter({ hasText: `report-${word}` });
  await expect(saved).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("user-message").last()).toContainText(
    `Attached report-${word}.pdf`,
  );
  await saved.getByTestId("action-open-page").click();
  await expect(page).toHaveURL(/\/pages\/[0-9a-f-]{36}$/);
  await expect(page.getByTestId("page-editor")).toContainText("Revenue grew in the north region", {
    timeout: 30_000,
  });
  await context.close();
});

test("the sample workspace is separate, labelled and removable", async ({ browser }) => {
  // V0/V1 has no onboarding panel; the sample workspace is created through its API and
  // then selected like any other workspace.
  const { context, page } = await newSignedInSession(browser, "f");
  const token = await accessTokenOf(page);
  const response = await fetch("http://127.0.0.1:8000/api/v1/me/sample-workspace", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  expect([200, 201]).toContain(response.status);
  const sample = (await response.json()) as { id: string; name: string; is_sample: boolean };
  expect(sample.is_sample).toBe(true);

  await page.goto("/ask");
  await page.getByRole("button", { name: /Account menu/ }).click();
  await page
    .getByRole("menuitem", {
      name: new RegExp(`^${sample.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`),
    })
    .click();
  const banner = page.getByTestId("sample-banner");
  await expect(banner).toBeVisible({ timeout: 60_000 });
  await expect(banner).toContainText(/examples/i);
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
