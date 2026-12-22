import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { chromium, expect, test as base, type Browser, type Page } from "@playwright/test";

import { newSignedInSession } from "./support/auth";
import { getBlocks } from "./support/db";
import { createIndexedPage, uniqueWord } from "./support/knowledge";
import {
  accessTokenOf,
  expectVoiceReleased,
  fakeMicArgs,
  installVoiceProbe,
  voiceProbe,
} from "./support/voice-audio";
import { waitForBlockText } from "./support/worker";

// Scenarios D, E, F by voice (M5).
//
// REAL: the browser capture pipeline (getUserMedia with echo cancellation, AudioWorklet
// downsampling to 16 kHz PCM16 frames, local VAD, WebSocket, Web Audio playback), the voice
// API (ticket auth, WebSocket protocol, Silero VAD), local ASR (faster-whisper) and local TTS
// (Kokoro), retrieval, the agent runtime, changesets, the collab document service, PostgreSQL.
// The microphone is Chromium's FAKE device fed with a REAL speech WAV (macOS `say`).
// SIMULATED: the LLM that writes answers/plans (e2e/support/mock-llm-server.ts) and auth
// (mock Supabase). Permission denial / missing device are simulated by overriding
// getUserMedia in the page (the fake-UI flag auto-accepts every prompt).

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

const shotsDir = process.env.E2E_SCREENSHOTS_DIR;
async function shot(page: Page, name: string): Promise<void> {
  if (!shotsDir) return;
  mkdirSync(shotsDir, { recursive: true });
  await page.screenshot({ path: join(shotsDir, `${name}.png`), fullPage: true });
}

async function openTalk(page: Page): Promise<void> {
  if (process.env.E2E_VOICE_DEBUG) {
    page.on("console", (m) => console.log(`[browser ${m.type()}] ${m.text()}`));
    page.on("pageerror", (e) => console.log(`[pageerror] ${e.message}`));
  }
  await page.goto("/talk");
  await expect(page.getByRole("heading", { level: 1, name: "Talk" })).toBeVisible();
  await expect(page.getByTestId("start-session")).toBeEnabled({ timeout: 60_000 });
}

const mic = (page: Page) => page.getByTestId("mic-indicator");
const turns = (page: Page) => page.getByTestId("voice-turn");

test.describe("Talk: navigation and idle state (no microphone until the click)", () => {
  test("sidebar and command palette open Talk; nothing is captured before Start", async ({
    browser,
  }) => {
    const { context, page } = await newSignedInSession(browser, "a");
    await installVoiceProbe(page);
    await page.goto("/inbox");
    await page
      .getByRole("navigation", { name: "Primary" })
      .getByRole("link", { name: "Talk" })
      .click();
    await expect(page).toHaveURL(/\/talk$/);
    await expect(page.getByTestId("talk-workspace-context")).toContainText("Workspace:");

    await page.goto("/inbox");
    await page.keyboard.press("Control+K");
    await page.getByRole("dialog").getByRole("option", { name: "Go to Talk" }).click();
    await expect(page).toHaveURL(/\/talk$/);

    await expect(page.getByTestId("voice-providers")).toContainText("Speech recognition: local");
    await expect(mic(page)).toHaveAttribute("data-state", "off");
    await expect(mic(page)).toContainText("Microphone is off");
    await expect(page.getByTestId("mode-ask")).toHaveAttribute("aria-checked", "true");
    await page.getByTestId("mode-delegate").click();
    await expect(page.getByTestId("delegate-approval-note")).toContainText("explicit approval");
    expect((await voiceProbe(page)).getUserMediaCalls).toBe(0);
    await shot(page, "talk-idle");
    await context.close();
  });
});

test.describe("Talk: permission and device problems", () => {
  for (const [name, problem, title] of [
    ["NotAllowedError", "mic-denied", "Microphone access was blocked"],
    ["NotFoundError", "no-device", "No microphone was found"],
  ] as const) {
    test(`${name} shows a clear state and opens no socket`, async ({ browser }) => {
      const { context, page } = await newSignedInSession(browser, "a");
      await installVoiceProbe(page);
      await page.addInitScript((errorName: string) => {
        navigator.mediaDevices.getUserMedia = () =>
          Promise.reject(new DOMException("simulated by the test", errorName));
      }, name);
      await openTalk(page);
      await page.getByTestId("start-session").click();
      const alert = page.getByTestId("voice-problem");
      await expect(alert).toHaveAttribute("data-problem", problem);
      await expect(alert).toContainText(title);
      await expect(mic(page)).toHaveAttribute("data-state", "off");
      await expect(page.getByTestId("start-session")).toBeEnabled();
      expect((await voiceProbe(page)).socketUrls).toHaveLength(0);
      await shot(page, `talk-${problem}`);
      await context.close();
    });
  }
});

test.describe("Talk: voice Ask (Scenario D) and cleanup", () => {
  test.use({ micWav: "ask-lantern.wav" });

  test("D: speak → transcript → streamed answer → TTS plays → citation opens the source page", async ({
    voiceBrowser: browser,
  }) => {
    test.setTimeout(240_000);
    const { context, page } = await newSignedInSession(browser, "a");
    const word = uniqueWord();
    const source = await createIndexedPage(page, "Lantern servicing", [
      "# Lantern servicing",
      "The lighthouse lantern is serviced every March by the harbor crew.",
      `Keep the ${word} logbook up to date.`,
    ]);
    await installVoiceProbe(page);
    await openTalk(page);

    await page.getByTestId("start-session").click();
    // The explicit click is the only thing that opened the microphone.
    await expect(mic(page)).toHaveAttribute("data-state", "listening", { timeout: 60_000 });
    await expect(mic(page)).toContainText("Microphone is ON");
    const probe = await voiceProbe(page);
    expect(probe.getUserMediaCalls).toBe(1);
    expect(probe.constraints[0]).toMatchObject({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    expect(probe.socketUrls[0]).not.toContain("ticket");
    await shot(page, "talk-listening");

    // Real ASR heard the real speech WAV.
    const turn = turns(page).first();
    await expect(turn.getByTestId("user-message")).toContainText(/lighthouse/i, {
      timeout: 120_000,
    });
    // Answer text streams in (mock LLM builds it from the retrieved evidence).
    const answer = turn.getByTestId("voice-answer");
    await expect(answer).toContainText(/lantern is serviced every March/i, { timeout: 120_000 });
    await shot(page, "talk-answer");

    // Real Kokoro audio reached Web Audio.
    await expect
      .poll(async () => (await voiceProbe(page)).scheduledSeconds, { timeout: 60_000 })
      .toBeGreaterThan(1);
    await expect(page.getByTestId("replay")).toBeEnabled({ timeout: 90_000 });

    // Validated citation chip → source page, opened in the app.
    await expect(turn).toHaveAttribute("data-status", "done", { timeout: 90_000 });
    const chip = answer.getByTestId("citation-chip").first();
    await expect(chip).toBeVisible();
    await shot(page, "talk-citations");
    // Leaving Talk to open a page ends the session (microphone released).
    await chip.click();
    await expect(page).toHaveURL(/\/pages\/[0-9a-f-]{36}/);
    await expectVoiceReleased(page);
    await expect(page.getByTestId("page-editor")).toContainText(
      /lighthouse|lantern|logbook|March/i,
      {
        timeout: 30_000,
      },
    );
    expect(source.id).toMatch(/[0-9a-f-]{36}/);
    await context.close();
  });

  test("stop, mute, route change and tab close all release the microphone and socket", async ({
    voiceBrowser: browser,
  }) => {
    test.setTimeout(120_000);
    const { context, page } = await newSignedInSession(browser, "a");
    await installVoiceProbe(page);
    await openTalk(page);

    // Stop button.
    await page.getByTestId("start-session").click();
    await expect(mic(page)).toHaveAttribute("data-state", "listening", { timeout: 60_000 });
    expect((await voiceProbe(page)).liveTracks).toBeGreaterThan(0);
    await page.getByTestId("mute-toggle").click();
    await expect(mic(page)).toHaveAttribute("data-state", "muted");
    await expect(page.getByTestId("mute-toggle")).toContainText("Unmute");
    await shot(page, "talk-muted");
    await page.getByTestId("mute-toggle").click();
    await expect(mic(page)).toHaveAttribute("data-state", "listening");
    await page.getByTestId("stop-session").click();
    await expect(mic(page)).toHaveAttribute("data-state", "off");
    await expectVoiceReleased(page);
    expect((await voiceProbe(page)).sentTypes).toEqual(
      expect.arrayContaining(["auth", "config", "mute", "unmute", "end"]),
    );

    // Route change away from Talk (client-side navigation).
    await page.getByTestId("start-session").click();
    await expect(mic(page)).toHaveAttribute("data-state", "listening", { timeout: 60_000 });
    await page
      .getByRole("navigation", { name: "Primary" })
      .getByRole("link", { name: "Capture", exact: true })
      .click();
    await expect(page).toHaveURL(/\/inbox$/);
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

    await openTalk(page);
    await page.getByTestId("start-session").click();
    await expect(mic(page)).toHaveAttribute("data-state", "listening", { timeout: 60_000 });
    await page.getByRole("button", { name: /Account menu/ }).click();
    await page.getByRole("menuitem", { name: second.name }).click();
    await expectVoiceReleased(page);
    await expect(page.getByTestId("talk-workspace-context")).toContainText(second.name);
    await expect(mic(page)).toHaveAttribute("data-state", "off");

    // Sign-out while live.
    await expect(page.getByTestId("start-session")).toBeEnabled({ timeout: 30_000 });
    await page.getByTestId("start-session").click();
    await expect(mic(page)).toHaveAttribute("data-state", "listening", { timeout: 60_000 });
    await page.getByRole("button", { name: /Account menu/ }).click();
    await page.getByRole("menuitem", { name: /Sign out/ }).click();
    await page.waitForURL(/\/sign-in/);
    await context.close();
  });

  test("tab close (pagehide) stops the session", async ({ voiceBrowser: browser }) => {
    test.setTimeout(120_000);
    const { context, page } = await newSignedInSession(browser, "a");
    await installVoiceProbe(page);
    await openTalk(page);
    await page.getByTestId("start-session").click();
    await expect(mic(page)).toHaveAttribute("data-state", "listening", { timeout: 60_000 });
    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide")));
    await expect(mic(page)).toHaveAttribute("data-state", "off");
    await expectVoiceReleased(page);
    await context.close();
  });
});

test.describe("Talk: barge-in (Scenario F)", () => {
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
    await openTalk(page);
    await page.getByTestId("start-session").click();
    await expect(mic(page)).toHaveAttribute("data-state", "listening", { timeout: 60_000 });

    const first = turns(page).first();
    await expect(first.getByTestId("user-message")).toContainText(/lighthouse|lantern/i, {
      timeout: 120_000,
    });
    // Devasya starts speaking the first answer.
    await expect
      .poll(async () => (await voiceProbe(page)).scheduledBuffers, { timeout: 90_000 })
      .toBeGreaterThan(0);
    await shot(page, "talk-speaking");

    // The user speaks again while the answer is still playing: playback stops at once and the
    // first turn is marked interrupted; the second utterance becomes its own turn.
    await expect(first).toHaveAttribute("data-status", "interrupted", { timeout: 90_000 });
    await expect(first.getByTestId("turn-interrupted")).toBeVisible();
    await expect.poll(async () => (await voiceProbe(page)).stoppedBuffers).toBeGreaterThan(0);
    expect((await voiceProbe(page)).sentTypes).toContain("interrupt");
    await shot(page, "talk-interrupted");

    const second = turns(page).nth(1);
    await expect(second.getByTestId("user-message")).toContainText(/harbor|bell/i, {
      timeout: 120_000,
    });
    await expect(second).toHaveAttribute("data-status", "done", { timeout: 120_000 });
    await expect(second.getByTestId("voice-answer")).not.toBeEmpty();
    // The cancelled turn's answer was not replaced or revived.
    await expect(first).toHaveAttribute("data-status", "interrupted");
    await shot(page, "talk-barge-in-done");
    await page.getByTestId("stop-session").click();
    await expectVoiceReleased(page);
    await context.close();
  });
});

test.describe("Talk: voice Delegate (Scenario E)", () => {
  test.use({ micWav: "delegate-note.wav" });

  test("E: speak a task → plan → changeset summary → explicit approve → applied", async ({
    voiceBrowser: browser,
  }) => {
    test.setTimeout(300_000);
    const { context, page } = await newSignedInSession(browser, "a");
    const word = uniqueWord();
    const source = await createIndexedPage(page, "Voice delegate", [
      `# Lighthouse ${word}`,
      `The lighthouse ${word} page lists the lantern crew.`,
    ]);
    const addition = `Call the ${word} lantern crew`;
    await installVoiceProbe(page);
    await openTalk(page);

    await page.getByTestId("mode-delegate").click();
    await page.getByTestId("input-push-to-talk").click();
    await page.getByTestId("start-session").click();
    await expect(mic(page)).toHaveAttribute("data-state", "waiting", { timeout: 60_000 });
    await expect(mic(page)).toContainText("not sending");

    // Hold the talk button while the recording plays; audio is sent only while held.
    const button = page.getByTestId("ptt-button");
    const box = (await button.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await expect(mic(page)).toHaveAttribute("data-state", "listening");
    await page.waitForTimeout(5500);
    await page.mouse.up();
    await expect(mic(page)).toHaveAttribute("data-state", "waiting");

    // Real ASR transcript, shown for review. The test edits it before sending: the mock LLM
    // is scripted by [[agent:...]] directives that cannot be spoken, so they are typed here.
    const draft = page.getByTestId("draft-text");
    await expect(draft).toHaveValue(/follow.?up note|lighthouse/i, { timeout: 120_000 });
    await shot(page, "talk-draft");
    await draft.fill(
      `Add a follow up note to the lighthouse page. [[agent:append ${source.id} | ${addition}]]`,
    );
    await page.getByTestId("draft-send").click();

    await expect(page.getByTestId("voice-run")).toBeVisible({ timeout: 60_000 });
    const card = page.getByTestId("voice-changeset");
    await expect(card).toBeVisible({ timeout: 180_000 });
    await expect(card.getByTestId("changeset-summary")).not.toBeEmpty();
    await expect(card.getByTestId("changeset-voice-hint")).toContainText("approve");
    await shot(page, "talk-changeset-pending");
    // Nothing is applied before the explicit click.
    expect((await getBlocks(source.id)).some((b) => b.text.includes(addition))).toBe(false);

    await card.getByTestId("changeset-approve").click();
    await expect(page.getByTestId("voice-changeset-decided")).toHaveAttribute(
      "data-status",
      "applied",
      { timeout: 90_000 },
    );
    await waitForBlockText(source.id, addition);
    await shot(page, "talk-changeset-applied");
    await page.getByTestId("stop-session").click();
    await expectVoiceReleased(page);
    await context.close();
  });
});
