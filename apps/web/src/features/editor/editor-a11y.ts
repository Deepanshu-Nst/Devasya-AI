/**
 * Accessible names for controls BlockNote renders without one (axe `label`):
 * the checkbox of every check-list item. It is labelled by the item's own text, falling back
 * to a generic name for empty items. Idempotent; safe to call on every DOM mutation.
 */
const CHECKBOX = '[data-content-type="checkListItem"] input[type="checkbox"]';

export function labelChecklistInputs(root: ParentNode): void {
  root.querySelectorAll<HTMLInputElement>(CHECKBOX).forEach((input) => {
    const text =
      input.closest('[data-content-type="checkListItem"]')?.querySelector("p")?.textContent ?? "";
    const label = text.trim() ? `Done: ${text.trim().slice(0, 120)}` : "Task done";
    if (input.getAttribute("aria-label") !== label) input.setAttribute("aria-label", label);
  });
}

/** Keeps check-list checkboxes labelled while the document changes. Returns a cleanup. */
export function observeEditorA11y(root: HTMLElement): () => void {
  labelChecklistInputs(root);
  let frame = 0;
  const observer = new MutationObserver(() => {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      labelChecklistInputs(root);
    });
  });
  observer.observe(root, { childList: true, subtree: true, characterData: true });
  return () => {
    observer.disconnect();
    if (frame) cancelAnimationFrame(frame);
  };
}

/** Accessible name of the editable document (BlockNote gives it role="textbox"). */
export const EDITOR_LABEL = "Page content";
