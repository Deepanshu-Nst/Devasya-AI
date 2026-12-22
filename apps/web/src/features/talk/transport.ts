/** Maximum bytes queued in the socket's send buffer (~4 s of 16 kHz PCM16) before dropping. */
export const MAX_BUFFERED_BYTES = 128 * 1024;

export interface SocketLike {
  readonly readyState: number;
  readonly bufferedAmount: number;
  send(data: string | ArrayBufferLike): void;
}
const OPEN = 1;

export type SendResult = "sent" | "dropped" | "closed";

/** Sends audio frames without letting the browser's send buffer grow without limit. */
export class FrameSender {
  dropped = 0;
  private dropping = false;

  constructor(
    private readonly socket: SocketLike,
    private readonly onDropStart: () => void,
    private readonly maxBuffered = MAX_BUFFERED_BYTES,
  ) {}

  send(frame: ArrayBufferLike): SendResult {
    if (this.socket.readyState !== OPEN) return "closed";
    if (this.socket.bufferedAmount > this.maxBuffered) {
      this.dropped += 1;
      if (!this.dropping) {
        this.dropping = true;
        this.onDropStart();
      }
      return "dropped";
    }
    this.dropping = false;
    this.socket.send(frame);
    return "sent";
  }
}

const BACKOFF_MS = [500, 1000, 2000, 4000, 8000] as const;
export const MAX_RECONNECT_ATTEMPTS = BACKOFF_MS.length;

/** Delay before reconnect attempt `attempt` (0-based); null when attempts are exhausted. */
export function backoffMs(attempt: number): number | null {
  return BACKOFF_MS[attempt] ?? null;
}

/** Close codes after which retrying cannot help (auth, origin, not configured). */
const FATAL_CLOSE_CODES = new Set([1008, 1013, 4401]);
export function isFatalClose(code: number): boolean {
  return FATAL_CLOSE_CODES.has(code);
}

/** `session.ended` reasons after which the client must not reconnect. */
export function isReconnectableEnd(reason: string): boolean {
  return reason === "server_shutdown" || reason === "error";
}

/**
 * The ticket is only ever sent to the API's own host. The server picks `ws_url` from the
 * request, so it must match the configured API origin (ws/wss mirrors http/https).
 */
export function resolveWsUrl(wsUrl: string, apiBase: string): string | null {
  try {
    const target = new URL(wsUrl);
    const api = new URL(apiBase);
    const expected = api.protocol === "https:" ? "wss:" : "ws:";
    if (target.protocol !== expected || target.host !== api.host) return null;
    return target.toString();
  } catch {
    return null;
  }
}

export type MicFailure = "mic-denied" | "no-device" | "mic-failed";

export function classifyMicError(error: unknown): MicFailure {
  const name = error instanceof DOMException || error instanceof Error ? error.name : "";
  if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") {
    return "mic-denied";
  }
  if (
    name === "NotFoundError" ||
    name === "DevicesNotFoundError" ||
    name === "OverconstrainedError"
  ) {
    return "no-device";
  }
  return "mic-failed";
}
