import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { findBlock, focusBlock, FOCUS_ATTRIBUTE } from "./focus-block";

function setup(): HTMLElement {
  const root = document.createElement("div");
  document.body.append(root);
  return root;
}

function block(id: string): HTMLElement {
  const el = document.createElement("div");
  el.dataset.id = id;
  el.scrollIntoView = vi.fn();
  return el;
}

describe("focusBlock", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
    document.body.innerHTML = "";
  });

  it("finds ids that are not valid selector tokens", () => {
    const root = setup();
    root.append(block("a~2"));
    expect(findBlock(root, "a~2")).not.toBeNull();
    expect(findBlock(root, "missing")).toBeNull();
  });

  it("scrolls to and highlights a block that is already rendered, then clears", () => {
    const root = setup();
    const el = block("b1");
    root.append(el);
    focusBlock(root, "b1", { highlightMs: 1000 });
    expect(el.scrollIntoView).toHaveBeenCalled();
    expect(el.getAttribute(FOCUS_ATTRIBUTE)).toBe("true");
    vi.advanceTimersByTime(1001);
    expect(el.hasAttribute(FOCUS_ATTRIBUTE)).toBe(false);
  });

  it("waits for a block that renders after the document synced", async () => {
    const root = setup();
    const onFocused = vi.fn();
    focusBlock(root, "late", { onFocused });
    const el = block("late");
    root.append(el);
    await Promise.resolve();
    await Promise.resolve();
    expect(onFocused).toHaveBeenCalledWith(el);
  });

  it("reports a timeout when the block never appears", () => {
    const root = setup();
    const onTimeout = vi.fn();
    focusBlock(root, "none", { timeoutMs: 500, onTimeout });
    vi.advanceTimersByTime(501);
    expect(onTimeout).toHaveBeenCalled();
  });
});
