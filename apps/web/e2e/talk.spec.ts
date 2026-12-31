import { chromium, expect, test as base, type Browser, type Page } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { answers, shot } from "./support/chat";
import { createIndexedPage, uniqueWord } from "./support/knowledge";
import {
  accessTokenOf,
  expectVoiceReleased,
  fakeMicArgs,
  installVoiceProbe,
  voiceProbe,
} from "./support/voice-audio";

// Voice in the chat (V0/V1: the microphone button of the /ask composer; the /talk page is
// gone and redirects to /ask).
//
// REAL: the browser capture pipeline (getUserMedia with echo cancellation, AudioWorklet
// downsampling to 16 kHz PCM16 frames, local VAD, WebSocket, Web Audio playback), the voice
// API (ticket auth, WebSocket protocol, Silero VAD), local ASR (faster-whisper) and local TTS
// (Kokoro), retrieval, conversations, PostgreSQL.
// The microphone is Chromium's FAKE device fed with a REAL speech WAV (macOS `say`).
// SIMULATED: the LLM that writes answers (e2e/support/mock-llm-server.ts) and auth
// (mock Supabase). Permission denial / missing device are simulated by overriding
// getUserMedia in the page (the fake-UI flag auto-accepts every prompt).
//
// When the API runs without the `speech` extra or the cached models, the capabilities
// endpoint reports voice as not set up and the mic says so: these tests are then SKIPPED
// (reported as not verified), never passed.

// A browser of its own per recording: Chromium's fake microphone file is a launch flag, and
// Playwright does not allow launchOptions to change inside a describe block.
const test = base.extend<{ micWav: string; voiceBrowser: Browser }>({
  micWav: ["ask-lantern.wav", { option: true }],
  // `provide` is Playwright's fixture callback (named `use` in the docs, which the React
  // hooks lint rule would mistake for React's `use`).
  voiceBrowser: async ({ micWav }, provide) => {
    const browser = await chromium.launch({ args: fakeMicArgs(micWav) });
    await provide(browser);
    await browser.close();
  },
});

const micButton = (page: Page) => page.getByTestId("composer-mic");
const mic = (page: Page) => page.getByTestId("mic-indicator");
const voiceBar = (page: Page) => page.getByTestId("voice-bar");
const CHECKING = "Checking whether voice is available…";
const NOT_SET_UP = "Voice isn't set up on this server";

/** Opens the chat and waits until the server said whether voice is available; skips if not. */
async function openChat(page: Page, path = "/ask"): Promise<void> {
  if (process.env.E2E_VOICE_DEBUG) {
    page.on("console", (m) => console.log(`[browser ${m.type()}] ${m.text()}`));
    page.on("pageerror", (e) => console.log(`[pageerror] ${e.message}`));
  }
  await page.goto(path);
  await expect(page.getByTestId("composer-input")).toBeVisible();
  await expect
    .poll(async () => micButton(page).getAttribute("aria-label"), { timeout: 60_000 })
    .not.toBe(CHECKING);
  const label = await micButton(page).getAttribute("aria-label");
  test.skip(
    label === NOT_SET_UP,
    "Voice is not set up on this API (speech extra or cached models missing): NOT VERIFIED",
  );
  await expect(micButton(page)).toBeEnabled();
}

async function startVoice(page: Page): Promise<void> {
  await micButton(page).click();
  await expect(voiceBar(page)).toBeVisible();
  await expect(mic(page)).toHaveAttribute("data-state", "listening", { timeout: 60_000 });
  await expect(page.getByTestId("voice-status")).toHaveText(/Listening…|Thinking…|Speaking…/);
}

test.describe("Voice: entry point and idle state (no microphone until the click)", () => {
  test("the mic is in the chat composer; /talk redirects; nothing is captured before the click", async ({
    browser,
  }) => {
    const { context, page } = await newSignedInSession(browser, "a");
    await installVoiceProbe(page);
    await page.goto("/talk");
    await expect(page).toHaveURL(/\/ask$/);
    await openChat(page);
    await expect(micButton(page)).toHaveAttribute("aria-label", "Talk to Devasya");
    // No separate voice page in the navigation or the palette.
    const sidebar = page.getByRole("complementary", { name: "Sidebar" });
    await expect(sidebar.getByRole("link", { name: "Talk", exact: true })).toHaveCount(0);
    await page.keyboard.press("Control+K");
    await expect(page.getByRole("dialog").getByRole("option", { name: "Go to Talk" })).toHaveCount(
      0,
    );
    await page.keyboard.press("Escape");

    await expect(voiceBar(page)).toHaveCount(0);
    await expect(mic(page)).toHaveCount(0);
    expect((await voiceProbe(page)).getUserMediaCalls).toBe(0);
    expect((await voiceProbe(page)).socketUrls).toHaveLength(0);
    await shot(page, "voice-idle");
    await context.close();
  });
});

test.describe("Voice: permission and device problems", () => {
  for (const [name, problem, text] of [
    [
      "NotAllowedError",
      "mic-denied",
      "Microphone access is blocked. Allow it in your browser settings.",
    ],
    ["NotFoundError", "no-device", "No microphone was found."],
  ] as const) {
    test(`${name} shows a clear message under the composer and opens no socket`, async ({
      browser,
    }) => {
      const { context, page } = await newSignedInSession(browser, "a");
      await installVoiceProbe(page);
      await page.addInitScript((errorName: string) => {
        navigator.mediaDevices.getUserMedia = () =>
          Promise.reject(new DOMException("simulated by the test", errorName));
      }, name);
      await openChat(page);
      await micButton(page).click();
      const alert = page.getByTestId("voice-problem");
      await expect(alert).toHaveText(text);
      // Back to typing: the bar is closed and the mic can be tried again.
      await expect(voiceBar(page)).toHaveCount(0);
      await expect(page.getByTestId("composer-input")).toBeVisible();
      await expect(micButton(page)).toBeEnabled();
      expect((await voiceProbe(page)).socketUrls).toHaveLength(0);
      await shot(page, `voice-${problem}`);
      await context.close();
    });
  }
});

test.describe("Voice: a spoken question in the chat (Scenario D) and cleanup", () => {
  test.use({ micWav: "ask-lantern.wav" });

  test("D: speak → transcript → answer in the thread → TTS plays → citation opens the source", async ({
    voiceBrowser: browser,
  }) => {
    test.setTimeout(240_000);
    const { context, page } = await newSignedInSession(browser, "a");
    const word = uniqueWord();
    await createIndexedPage(page, "Lantern servicing", [
      "# Lantern servicing",
      "The lighthouse lantern is serviced every March by the harbor crew.",
      `Keep the ${word} logbook up to date.`,
    ]);
    await installVoiceProbe(page);
    await openChat(page);

    await startVoice(page);
    // The explicit click is the only thing that opened the microphone.
    const probe = await voiceProbe(page);
    expect(probe.getUserMediaCalls).toBe(1);
    expect(probe.constraints[0]).toMatchObject({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    expect(probe.socketUrls[0]).not.toContain("ticket");
    // While voice is on, the bar replaces the text box.
    await expect(page.getByTestId("composer-input")).toHaveCount(0);
    await shot(page, "voice-listening");

    // Real ASR heard the real speech WAV: live in the bar, then as the user's turn.
    await expect(
      page
        .getByTestId("voice-partial")
        .or(page.getByTestId("user-message"))
        .filter({ hasText: /lighthouse/i })
        .first(),
    ).toBeVisible({ timeout: 120_000 });

    // The finished turn is stored in a conversation that the chat opens (/ask/<id>).
    await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/, { timeout: 120_000 });
    const conversationUrl = page.url();
    await expect(page.getByTestId("user-message").first()).toContainText(/lighthouse/i, {
      timeout: 120_000,
    });
    const answer = answers(page).first();
    await expect(answer).toContainText(/lantern is serviced every March/i, { timeout: 120_000 });
    await expect(answer).toHaveAttribute("data-status", "completed");
    await expect(answer).toHaveAttribute("data-answer-mode", "workspace");
    await shot(page, "voice-answer");

    // Real Kokoro audio reached Web Audio.
    await expect
      .poll(async () => (await voiceProbe(page)).scheduledSeconds, { timeout: 60_000 })
      .toBeGreaterThan(1);

    // End: the bar closes and everything is released; the turn stays in the conversation.
    await page.getByTestId("voice-end").click();
    await expect(voiceBar(page)).toHaveCount(0);
    await expectVoiceReleased(page);
    expect((await voiceProbe(page)).sentTypes).toEqual(
      expect.arrayContaining(["auth", "config", "end"]),
    );
    await page.reload();
    await expect(page).toHaveURL(conversationUrl);
    await expect(page.getByTestId("user-message").first()).toContainText(/lighthouse/i, {
      timeout: 30_000,
    });
    await expect(answers(page).first()).toContainText(/lantern is serviced every March/i);

    // Validated citation chip → the page it cites. User "a" keeps identical lantern pages
    // from earlier runs, so the cited page may be an older copy of the one created above.
    const chip = answers(page).first().getByTestId("citation-chip").first();
    await expect(chip).toBeVisible();
    const citedPage = /\/pages\/([0-9a-f-]{36})/.exec((await chip.getAttribute("href")) ?? "")?.[1];
    expect(citedPage).toBeTruthy();
    await chip.click();
    await expect(page).toHaveURL(new RegExp(`/pages/${citedPage}`));
    await expect(page.getByTestId("page-editor")).toContainText(
      /lighthouse|lantern|logbook|March/i,
      { timeout: 30_000 },
    );
    await context.close();
  });

  test("Stop speaking interrupts the spoken answer", async ({ voiceBrowser: browser }) => {
    test.setTimeout(240_000);
    const { context, page } = await newSignedInSession(browser, "a");
    const word = uniqueWord();
    await createIndexedPage(page, "Lantern stop", [
      "# Lantern servicing schedule",
      "The lighthouse lantern servicing schedule says the lantern is serviced every March by the harbor crew, and the lens is polished every September before the storm season begins.",
      `Keep the ${word} logbook up to date.`,
    ]);
    await installVoiceProbe(page);
    await openChat(page);
    await startVoice(page);

    // Devasya starts speaking the answer; the user stops it with the button.
    await expect
      .poll(async () => (await voiceProbe(page)).scheduledBuffers, { timeout: 120_000 })
      .toBeGreaterThan(0);
    const stop = page.getByTestId("voice-stop-speaking");
    await expect(stop).toBeEnabled();
    await stop.click();
    await expect.poll(async () => (await voiceProbe(page)).sentTypes).toContain("interrupt");
    await expect.poll(async () => (await voiceProbe(page)).stoppedBuffers).toBeGreaterThan(0);
    // The session stays open for the next question.
    await expect(voiceBar(page)).toBeVisible();
    await shot(page, "voice-stopped-speaking");
    await page.getByTestId("voice-end").click();
    await expectVoiceReleased(page);
    await context.close();
  });

  test("End, route change and tab close all release the microphone and socket", async ({
    voiceBrowser: browser,
  }) => {
    test.setTimeout(120_000);
    const { context, page } = await newSignedInSession(browser, "a");
    await installVoiceProbe(page);
    await openChat(page);

    // End button.
    await startVoice(page);
    expect((await voiceProbe(page)).liveTracks).toBeGreaterThan(0);
    await page.getByTestId("voice-end").click();
    await expect(voiceBar(page)).toHaveCount(0);
    await expectVoiceReleased(page);
    expect((await voiceProbe(page)).sentTypes).toEqual(
      expect.arrayContaining(["auth", "config", "end"]),
    );

    // Route change away from the chat (client-side navigation).
    await startVoice(page);
    await page.getByTestId("nav-pages").click();
    await expect(page).toHaveURL(/\/pages$/);
    await expectVoiceReleased(page);

    // Tab close (pagehide).
    await page.getByTestId("nav-home").click();
    await expect(page).toHaveURL(/\/ask$/);
    await expect(micButton(page)).toBeEnabled({ timeout: 30_000 });
    await startVoice(page);
    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide")));
    await expect(voiceBar(page)).toHaveCount(0);
    await expectVoiceReleased(page);
    await context.close();
  });

  test("sign-out and workspace switch end the live session", async ({ voiceBrowser: browser }) => {
    test.setTimeout(180_000);
    const { context, page } = await newSignedInSession(browser, "a");
    await installVoiceProbe(page);

    // A second workspace for user a (created with the user's own token, test-only).
    const token = await accessTokenOf(page);
    const created = await fetch("http://127.0.0.1:8000/api/v1/workspaces", {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ name: `Voice switch ${uniqueWord()}` }),
    });
    expect(created.status).toBe(201);
    const second = (await created.json()) as { id: string; name: string };

    await openChat(page);
    await startVoice(page);
    await page.getByRole("button", { name: /Account menu/ }).click();
    await page.getByRole("menuitem", { name: second.name }).click();
    await expectVoiceReleased(page);
    await expect(page.getByTestId("workspace-name")).toContainText(second.name);
    await expect(voiceBar(page)).toHaveCount(0);

    // Sign-out while live.
    await expect(micButton(page)).toBeEnabled({ timeout: 30_000 });
    await startVoice(page);
    await page.getByRole("button", { name: /Account menu/ }).click();
    await page.getByRole("menuitem", { name: /Sign out/ }).click();
    await page.waitForURL(/\/sign-in/);
    await context.close();
  });
});

test.describe("Voice: barge-in (Scenario F)", () => {
  test.use({ micWav: "barge-in.wav" });

  test("F: speaking over Devasya stops playback, cancels the old turn and answers the new utterance", async ({
    voiceBrowser: browser,
  }) => {
    test.setTimeout(240_000);
    const { context, page } = await newSignedInSession(browser, "a");
    const word = uniqueWord();
    await createIndexedPage(page, "Lantern schedule", [
      "# Lantern servicing schedule",
      "The lighthouse lantern servicing schedule says the lantern is serviced every March by the harbor crew, and the lens is polished every September before the storm season begins.",
      `Keep the ${word} logbook up to date.`,
    ]);
    await installVoiceProbe(page);
    await openChat(page);
    await startVoice(page);

    await expect(
      page
        .getByTestId("voice-partial")
        .or(page.getByTestId("user-message"))
        .filter({ hasText: /lighthouse|lantern/i })
        .first(),
    ).toBeVisible({ timeout: 120_000 });
    // Devasya starts speaking the first answer.
    await expect
      .poll(async () => (await voiceProbe(page)).scheduledBuffers, { timeout: 90_000 })
      .toBeGreaterThan(0);
    await shot(page, "voice-speaking");

    // The user speaks again while the answer is still playing: playback stops at once and
    // the client tells the server; the second utterance becomes its own turn.
    await expect
      .poll(async () => (await voiceProbe(page)).stoppedBuffers, { timeout: 90_000 })
      .toBeGreaterThan(0);
    expect((await voiceProbe(page)).sentTypes).toContain("interrupt");
    await shot(page, "voice-interrupted");

    // Both turns land in the same conversation; the second one is answered.
    await expect(page).toHaveURL(/\/ask\/[0-9a-f-]{36}$/, { timeout: 120_000 });
    const conversationUrl = page.url();
    await expect(
      page
        .getByTestId("user-message")
        .filter({ hasText: /harbor|bell/i })
        .first(),
    ).toBeVisible({ timeout: 120_000 });
    await expect
      .poll(async () => page.getByTestId("user-message").count(), { timeout: 120_000 })
      .toBeGreaterThanOrEqual(2);
    await expect(answers(page).last()).not.toBeEmpty({ timeout: 120_000 });
    await shot(page, "voice-barge-in-done");
    await page.getByTestId("voice-end").click();
    await expectVoiceReleased(page);
    // The conversation in the URL holds the voice turns.
    expect(page.url()).toBe(conversationUrl);
    await page.reload();
    await expect
      .poll(async () => page.getByTestId("user-message").count(), { timeout: 30_000 })
      .toBeGreaterThanOrEqual(2);
    await context.close();
  });
});
