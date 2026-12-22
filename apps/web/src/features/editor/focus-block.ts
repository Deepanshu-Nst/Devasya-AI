/**
 * Scrolls a BlockNote block into view and highlights it. Blocks render only after the
 * document synced, so the helper waits (MutationObserver) for `[data-id="<id>"]` to appear
 * under `root`, up to `timeoutMs`. Returns a cleanup function.
 */
export interface FocusBlockOptions {
  timeoutMs?: number;
  highlightMs?: number;
  onFocused?: (element: HTMLElement) => void;
  onTimeout?: () => void;
}

export const FOCUS_ATTRIBUTE = "data-block-focus";

export function findBlock(root: ParentNode, sourceBlockId: string): HTMLElement | null {
  // Compare dataset values instead of building a selector: ids may contain "~".
  for (const element of root.querySelectorAll<HTMLElement>("[data-id]")) {
    if (element.dataset.id === sourceBlockId) return element;
  }
  return null;
}

export function focusBlock(
  root: ParentNode & Node,
  sourceBlockId: string,
  options: FocusBlockOptions = {},
): () => void {
  const { timeoutMs = 20_000, highlightMs = 6_000 } = options;
  let observer: MutationObserver | null = null;
  let timeout: ReturnType<typeof setTimeout> | undefined;
  let clearHighlight: ReturnType<typeof setTimeout> | undefined;
  let target: HTMLElement | null = null;

  const reveal = (element: HTMLElement): void => {
    target = element;
    const reduced =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    element.scrollIntoView({ block: "center", behavior: reduced ? "auto" : "smooth" });
    element.setAttribute(FOCUS_ATTRIBUTE, "true");
    element.style.outline = "2px solid var(--accent)";
    element.style.outlineOffset = "2px";
    element.style.borderRadius = "6px";
    element.style.backgroundColor = "color-mix(in srgb, var(--accent) 14%, transparent)";
    options.onFocused?.(element);
    clearHighlight = setTimeout(() => removeHighlight(element), highlightMs);
  };

  function removeHighlight(element: HTMLElement): void {
    element.removeAttribute(FOCUS_ATTRIBUTE);
    element.style.outline = "";
    element.style.outlineOffset = "";
    element.style.borderRadius = "";
    element.style.backgroundColor = "";
  }

  const existing = findBlock(root, sourceBlockId);
  if (existing) {
    reveal(existing);
  } else {
    observer = new MutationObserver(() => {
      const found = findBlock(root, sourceBlockId);
      if (!found) return;
      observer?.disconnect();
      observer = null;
      if (timeout) clearTimeout(timeout);
      reveal(found);
    });
    observer.observe(root, { childList: true, subtree: true });
    timeout = setTimeout(() => {
      observer?.disconnect();
      observer = null;
      options.onTimeout?.();
    }, timeoutMs);
  }

  return () => {
    observer?.disconnect();
    if (timeout) clearTimeout(timeout);
    if (clearHighlight) clearTimeout(clearHighlight);
    if (target) removeHighlight(target);
  };
}
