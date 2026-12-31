import { describe, expect, it, vi } from "vitest";

import {
  backoffMs,
  classifyMicError,
  FrameSender,
  isFatalClose,
  isReconnectableEnd,
  MAX_BUFFERED_BYTES,
  MAX_RECONNECT_ATTEMPTS,
  resolveWsUrl,
  type SocketLike,
} from "./transport";

function socket(overrides: Partial<SocketLike> = {}) {
  const send = vi.fn();
  return { readyState: 1, bufferedAmount: 0, send, ...overrides } as SocketLike & {
    send: typeof send;
  };
}

describe("FrameSender", () => {
  it("sends while the buffer is small", () => {
    const s = socket();
    const sender = new FrameSender(s, vi.fn());
    expect(sender.send(new ArrayBuffer(640))).toBe("sent");
    expect(s.send).toHaveBeenCalledTimes(1);
  });

  it("drops (never queues) above the cap and warns once per episode", () => {
    const warn = vi.fn();
    const s = socket({ bufferedAmount: MAX_BUFFERED_BYTES + 1 });
    const sender = new FrameSender(s, warn);
    expect(sender.send(new ArrayBuffer(640))).toBe("dropped");
    expect(sender.send(new ArrayBuffer(640))).toBe("dropped");
    expect(s.send).not.toHaveBeenCalled();
    expect(sender.dropped).toBe(2);
    expect(warn).toHaveBeenCalledTimes(1);
    Object.assign(s, { bufferedAmount: 0 });
    expect(sender.send(new ArrayBuffer(640))).toBe("sent");
    Object.assign(s, { bufferedAmount: MAX_BUFFERED_BYTES + 1 });
    sender.send(new ArrayBuffer(640));
    expect(warn).toHaveBeenCalledTimes(2);
  });

  it("does nothing on a socket that is not open", () => {
    const s = socket({ readyState: 3 });
    expect(new FrameSender(s, vi.fn()).send(new ArrayBuffer(8))).toBe("closed");
    expect(s.send).not.toHaveBeenCalled();
  });
});

describe("reconnect policy", () => {
  it("backs off exponentially and then gives up", () => {
    const delays = Array.from({ length: MAX_RECONNECT_ATTEMPTS }, (_, i) => backoffMs(i));
    expect(delays).toEqual([500, 1000, 2000, 4000, 8000]);
    expect(backoffMs(MAX_RECONNECT_ATTEMPTS)).toBeNull();
  });

  it("does not retry auth/origin/unavailable closes or deliberate session ends", () => {
    expect(isFatalClose(4401)).toBe(true);
    expect(isFatalClose(1008)).toBe(true);
    expect(isFatalClose(1006)).toBe(false);
    expect(isReconnectableEnd("server_shutdown")).toBe(true);
    for (const reason of ["client_end", "idle_timeout", "session_timeout", "token_expired"]) {
      expect(isReconnectableEnd(reason)).toBe(false);
    }
  });
});

describe("resolveWsUrl", () => {
  it("accepts the API's own host with the matching scheme", () => {
    expect(resolveWsUrl("ws://127.0.0.1:8000/api/v1/voice/ws", "http://127.0.0.1:8000")).toBe(
      "ws://127.0.0.1:8000/api/v1/voice/ws",
    );
    expect(resolveWsUrl("wss://api.x.test/api/v1/voice/ws", "https://api.x.test")).not.toBeNull();
  });

  it("refuses other hosts, downgraded schemes and garbage (the ticket must not leak)", () => {
    expect(resolveWsUrl("ws://evil.test/api/v1/voice/ws", "http://127.0.0.1:8000")).toBeNull();
    expect(resolveWsUrl("ws://api.x.test/ws", "https://api.x.test")).toBeNull();
    expect(resolveWsUrl("http://127.0.0.1:8000/ws", "http://127.0.0.1:8000")).toBeNull();
    expect(resolveWsUrl("not a url", "http://127.0.0.1:8000")).toBeNull();
  });
});

describe("classifyMicError", () => {
  it("maps getUserMedia failures", () => {
    expect(classifyMicError(new DOMException("x", "NotAllowedError"))).toBe("mic-denied");
    expect(classifyMicError(new DOMException("x", "SecurityError"))).toBe("mic-denied");
    expect(classifyMicError(new DOMException("x", "NotFoundError"))).toBe("no-device");
    expect(classifyMicError(new DOMException("x", "NotReadableError"))).toBe("mic-failed");
    expect(classifyMicError("boom")).toBe("mic-failed");
  });
});
