import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@devasya/ui/components/tooltip";

import { INITIAL_TALK_STATE } from "../talk/state";
import { appendToDraft } from "./chat-context";
import { Composer } from "./composer";
import { quotedPrompt, SELECTION_PROMPTS, SelectionToolbar } from "./selection-toolbar";

function Chat() {
  const [draft, setDraft] = useState("");
  const ref = useRef<HTMLTextAreaElement | null>(null);
  return (
    <TooltipProvider>
      <div data-answer-body="">
        <p data-testid="answer-text">Rewards shape behaviour over many episodes.</p>
      </div>
      <p data-testid="outside">Not an answer.</p>
      <SelectionToolbar
        onQuote={(text) => {
          setDraft((current) => appendToDraft(current, text));
          ref.current?.focus();
        }}
      />
      <Composer
        value={draft}
        onChange={setDraft}
        textareaRef={ref}
        lastAnswer={null}
        streaming={false}
        busy={false}
        error={null}
        onError={vi.fn()}
        onStop={vi.fn()}
        onAsk={vi.fn()}
        onCapture={vi.fn(async () => true)}
        onTask={vi.fn(async () => true)}
        onAttach={vi.fn(async () => true)}
        attachBlocked={null}
        voice={{
          available: true,
          reason: null,
          open: false,
          state: INITIAL_TALK_STATE,
          problem: null,
          start: vi.fn(),
          end: vi.fn(),
          stopSpeaking: vi.fn(),
        }}
      />
    </TooltipProvider>
  );
}

/** Selects `length` characters of the element's text from `start`, then releases the mouse. */
async function select(el: HTMLElement, start: number, length: number) {
  const text = el.firstChild!;
  const range = document.createRange();
  range.setStart(text, start);
  range.setEnd(text, start + length);
  const selection = window.getSelection()!;
  selection.removeAllRanges();
  selection.addRange(range);
  await act(async () => {
    fireEvent.mouseUp(el);
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

describe("selection toolbar", () => {
  it("fills the composer with the quoted selection and a follow-up prompt", async () => {
    const user = userEvent.setup();
    render(<Chat />);
    await select(screen.getByTestId("answer-text"), 0, 7);
    const toolbar = screen.getByRole("toolbar", { name: "Selected text" });
    expect(toolbar).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Ask follow-up" }));
    expect(screen.getByTestId("composer-input")).toHaveValue(
      `> Rewards\n\n${SELECTION_PROMPTS.followUp}`,
    );
    expect(screen.getByTestId("composer-input")).toHaveFocus();
    expect(screen.queryByTestId("selection-toolbar")).toBeNull();
  });

  it("offers Rewrite this, which adds a rewrite prompt", async () => {
    const user = userEvent.setup();
    render(<Chat />);
    await select(screen.getByTestId("answer-text"), 8, 5);
    await user.click(screen.getByRole("button", { name: "Rewrite this" }));
    expect(screen.getByTestId("composer-input")).toHaveValue(
      quotedPrompt("shape", SELECTION_PROMPTS.rewrite),
    );
  });

  it("ignores selections outside answers and dismisses on Escape or a click elsewhere", async () => {
    render(<Chat />);
    await select(screen.getByTestId("outside"), 0, 3);
    expect(screen.queryByTestId("selection-toolbar")).toBeNull();

    await select(screen.getByTestId("answer-text"), 0, 7);
    expect(screen.getByTestId("selection-toolbar")).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByTestId("selection-toolbar")).toBeNull();

    await select(screen.getByTestId("answer-text"), 0, 7);
    fireEvent.mouseDown(screen.getByTestId("outside"));
    expect(screen.queryByTestId("selection-toolbar")).toBeNull();
  });

  it("is reachable from the keyboard with Tab after selecting", async () => {
    render(<Chat />);
    await select(screen.getByTestId("answer-text"), 0, 7);
    fireEvent.keyDown(document, { key: "Tab" });
    expect(screen.getByRole("button", { name: "Ask follow-up" })).toHaveFocus();
  });

  it("quotes every line and cuts very long selections", () => {
    expect(quotedPrompt("a\nb", "Why? ")).toBe("> a\n> b\n\nWhy? ");
    expect(quotedPrompt("x".repeat(2000), "").length).toBeLessThan(1300);
  });
});
