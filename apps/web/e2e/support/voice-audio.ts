import { fileURLToPath } from "node:url";

import type { BrowserContext, Page } from "@playwright/test";

/**
 * Voice E2E helpers.
 *
 * REAL: the browser's capture pipeline (getUserMedia, AudioContext, AudioWorklet, WebSocket,
 * Web Audio playback). Chromium feeds a REAL speech WAV (macOS `say`) through its fake
 * microphone device, so the worklet downsamples and frames real audio.
 *
 * The probe below only OBSERVES: it counts scheduled playback buffers, records the
 * getUserMedia constraints and tracks which tracks/contexts/sockets are still open. It never
 * stores or exports audio samples.
 */

export const fixturePath = (name: string): string =>
  fileURLToPath(new URL(`../fixtures/voice/${name}`, import.meta.url));

/** Chromium launch flags: auto-accept the permission prompt and play `wav` as the microphone. */
export function fakeMicArgs(wav: string): string[] {
  return [
    "--use-fake-ui-for-media-stream",
    "--use-fake-device-for-media-stream",
    // %noloop: the file plays once, then the device stays silent.
    `--use-file-for-fake-audio-capture=${fixturePath(wav)}%noloop`,
    "--autoplay-policy=no-user-gesture-required",
    // Same opt-in flags as playwright.config.ts (empty by default).
    ...(process.env.E2E_CHROMIUM_ARGS ?? "").split(/\s+/).filter(Boolean),
  ];
}

export interface VoiceProbe {
  getUserMediaCalls: number;
  constraints: MediaStreamConstraints[];
  scheduledBuffers: number;
  scheduledSeconds: number;
  stoppedBuffers: number;
  liveTracks: number;
  openContexts: number;
  openSockets: number;
  socketUrls: string[];
  /** Text message types sent by the client (never payloads). */
  sentTypes: string[];
  binaryFramesSent: number;
}

/** Install before any navigation. */
export async function installVoiceProbe(target: Page | BrowserContext): Promise<void> {
  await target.addInitScript(() => {
    const probe = {
      getUserMediaCalls: 0,
      constraints: [] as unknown[],
      scheduledBuffers: 0,
      scheduledSeconds: 0,
      stoppedBuffers: 0,
      streams: [] as MediaStream[],
      contexts: [] as AudioContext[],
      sockets: [] as WebSocket[],
      sentTypes: [] as string[],
      binaryFramesSent: 0,
    };
    (window as unknown as { __voiceProbe: typeof probe }).__voiceProbe = probe;

    const devices = navigator.mediaDevices;
    if (devices?.getUserMedia) {
      const original = devices.getUserMedia.bind(devices);
      devices.getUserMedia = async (constraints?: MediaStreamConstraints) => {
        probe.getUserMediaCalls += 1;
        probe.constraints.push(constraints);
        const stream = await original(constraints);
        probe.streams.push(stream);
        return stream;
      };
    }

    const NativeContext = window.AudioContext;
    class ProbedContext extends NativeContext {
      constructor(options?: AudioContextOptions) {
        super(options);
        probe.contexts.push(this);
      }
    }
    window.AudioContext = ProbedContext;

    const start = AudioBufferSourceNode.prototype.start;
    AudioBufferSourceNode.prototype.start = function (...args: Parameters<typeof start>) {
      probe.scheduledBuffers += 1;
      probe.scheduledSeconds += this.buffer?.duration ?? 0;
      (this as unknown as { __started: boolean }).__started = true;
      return start.apply(this, args);
    };
    const stop = AudioBufferSourceNode.prototype.stop;
    AudioBufferSourceNode.prototype.stop = function (...args: Parameters<typeof stop>) {
      if ((this as unknown as { __started?: boolean }).__started) probe.stoppedBuffers += 1;
      return stop.apply(this, args);
    };

    const NativeSocket = window.WebSocket;
    class ProbedSocket extends NativeSocket {
      constructor(url: string | URL, protocols?: string | string[]) {
        super(url, protocols);
        if (String(url).includes("/voice/ws")) probe.sockets.push(this);
      }
      override send(data: string | ArrayBufferLike | Blob | ArrayBufferView): void {
        if (probe.sockets.includes(this)) {
          if (typeof data === "string") {
            try {
              probe.sentTypes.push(String((JSON.parse(data) as { type?: unknown }).type));
            } catch {
              probe.sentTypes.push("?");
            }
          } else {
            probe.binaryFramesSent += 1;
          }
        }
        super.send(data);
      }
    }
    window.WebSocket = ProbedSocket;
  });
}

export function voiceProbe(page: Page): Promise<VoiceProbe> {
  return page.evaluate(() => {
    const probe = (
      window as unknown as {
        __voiceProbe: {
          getUserMediaCalls: number;
          constraints: MediaStreamConstraints[];
          scheduledBuffers: number;
          scheduledSeconds: number;
          stoppedBuffers: number;
          streams: MediaStream[];
          contexts: AudioContext[];
          sockets: WebSocket[];
          sentTypes: string[];
          binaryFramesSent: number;
        };
      }
    ).__voiceProbe;
    return {
      getUserMediaCalls: probe.getUserMediaCalls,
      constraints: probe.constraints,
      scheduledBuffers: probe.scheduledBuffers,
      scheduledSeconds: probe.scheduledSeconds,
      stoppedBuffers: probe.stoppedBuffers,
      liveTracks: probe.streams.flatMap((s) => s.getTracks()).filter((t) => t.readyState === "live")
        .length,
      openContexts: probe.contexts.filter((c) => c.state !== "closed").length,
      openSockets: probe.sockets.filter((s) => s.readyState < 2).length,
      socketUrls: probe.sockets.map((s) => s.url),
      sentTypes: probe.sentTypes,
      binaryFramesSent: probe.binaryFramesSent,
    };
  });
}

/** Everything that holds the microphone or the voice socket is released. */
export async function expectVoiceReleased(page: Page): Promise<void> {
  const { expect } = await import("@playwright/test");
  await expect
    .poll(async () => {
      const p = await voiceProbe(page);
      return { tracks: p.liveTracks, contexts: p.openContexts, sockets: p.openSockets };
    })
    .toEqual({ tracks: 0, contexts: 0, sockets: 0 });
}

/** The signed-in user's bearer token, taken from an API request the app itself makes (test-only). */
export async function accessTokenOf(page: Page, path = "/ask"): Promise<string> {
  const request = page.waitForRequest(
    (r) => r.url().includes("/api/v1/") && Boolean(r.headers()["authorization"]),
  );
  await page.goto(path);
  const header = (await request).headers()["authorization"] ?? "";
  const token = header.replace(/^Bearer\s+/i, "");
  if (!token) throw new Error("no bearer token observed");
  return token;
}
