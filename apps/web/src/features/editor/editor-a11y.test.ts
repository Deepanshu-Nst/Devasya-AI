import { describe, expect, it } from "vitest";

import { labelChecklistInputs, observeEditorA11y } from "./editor-a11y";

function checklist(text: string): string {
  return `<div class="bn-block-content" data-content-type="checkListItem"><div contenteditable="false"><input type="checkbox"></div><p>${text}</p></div>`;
}

describe("labelChecklistInputs", () => {
  it("names each check-list checkbox after its text", () => {
    const root = document.createElement("div");
    root.innerHTML = checklist("Chase Stripe") + checklist("");
    labelChecklistInputs(root);
    const [first, second] = root.querySelectorAll("input");
    expect(first).toHaveAttribute("aria-label", "Done: Chase Stripe");
    expect(second).toHaveAttribute("aria-label", "Task done");
  });

  it("labels checkboxes added later", async () => {
    const root = document.createElement("div");
    document.body.appendChild(root);
    const stop = observeEditorA11y(root);
    root.innerHTML = checklist("Ship it");
    await new Promise((resolve) => requestAnimationFrame(() => resolve(null)));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(root.querySelector("input")).toHaveAttribute("aria-label", "Done: Ship it");
    stop();
    root.remove();
  });
});
