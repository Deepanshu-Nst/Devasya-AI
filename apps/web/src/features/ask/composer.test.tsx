import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@devasya/ui/components/tooltip";

import { INITIAL_TALK_STATE, type TalkState } from "../talk/state";
import {
  Composer,
  CONFIRM_TASK,
  HINTS,
  VOICE_CONFIRM,
  VOICE_NOT_SET_UP,
  type ComposerProps,
  type ComposerVoice,
  type VoiceConfirmationView,
} from "./composer";

function voice(patch: Partial<ComposerVoice> = {}): ComposerVoice {
  return {
    available: true,
    reason: null,
    open: false,
    state: INITIAL_TALK_STATE,
    problem: null,
    start: vi.fn(),
    end: vi.fn(),
    stopSpeaking: vi.fn(),
    ...patch,
  };
}

function setup(props: Partial<ComposerProps> = {}) {
  const handlers = {
    onAsk: vi.fn(),
    onCapture: vi.fn(async () => true),
    onTask: vi.fn(async () => true),
    onAttach: vi.fn(async () => true),
    onStop: vi.fn(),
    onError: vi.fn(),
  };
  function Harness() {
    const [value, setValue] = useState("");
    const [error, setError] = useState<string | null>(null);
    return (
      <TooltipProvider>
        <Composer
          value={value}
          onChange={setValue}
          lastAnswer={null}
          streaming={false}
          busy={false}
          error={error}
          attachBlocked={null}
          voice={voice()}
          {...handlers}
          onError={(message) => {
            handlers.onError(message);
            setError(message);
          }}
          {...props}
        />
      </TooltipProvider>
    );
  }
  render(<Harness />);
  return { ...handlers, input: screen.queryByTestId("composer-input")! };
}

describe("Composer", () => {
  it("sends a question with Enter and clears the input", async () => {
    const { onAsk, input } = setup();
    await userEvent.type(input, "What is reinforcement learning?{Enter}");
    expect(onAsk).toHaveBeenCalledWith("What is reinforcement learning?");
    expect(input).toHaveValue("");
    expect(screen.queryByTestId("composer-hint")).toBeNull();
  });

  it("keeps Shift+Enter as a new line", async () => {
    const { onAsk, input } = setup();
    await userEvent.type(input, "line one{Shift>}{Enter}{/Shift}line two");
    expect(onAsk).not.toHaveBeenCalled();
    expect(input).toHaveValue("line one\nline two");
  });

  it("says before sending that a 'save' message becomes a page", async () => {
    const { onCapture, input } = setup();
    await userEvent.type(input, "Save: launch moved to Friday");
    expect(screen.getByTestId("composer-hint")).toHaveTextContent(HINTS.capture);
    await userEvent.click(screen.getByTestId("ask-send"));
    expect(onCapture).toHaveBeenCalledWith(
      "launch moved to Friday",
      "Save: launch moved to Friday",
    );
    expect(input).toHaveValue("");
  });

  it("says before sending that an edit request starts a task", async () => {
    const { onTask, input } = setup({ lastAnswer: "Findings." });
    await userEvent.type(input, "Update the project page with these findings.");
    expect(screen.getByTestId("composer-hint")).toHaveTextContent(HINTS.task);
    await userEvent.keyboard("{Enter}");
    expect(onTask).toHaveBeenCalledWith(
      "Update the project page with these findings.",
      expect.stringContaining('"""\nFindings.\n"""'),
    );
  });

  it("'Just ask instead' answers that message normally, once", async () => {
    const { onAsk, onTask, input } = setup();
    await userEvent.type(input, "Create a page for the offsite");
    await userEvent.click(screen.getByTestId("composer-just-ask"));
    expect(screen.queryByTestId("composer-hint")).toBeNull();
    await userEvent.keyboard("{Enter}");
    expect(onTask).not.toHaveBeenCalled();
    expect(onAsk).toHaveBeenCalledWith("Create a page for the offsite");
    await userEvent.type(input, "Create a page for the retro");
    expect(screen.getByTestId("composer-hint")).toHaveTextContent(HINTS.task);
  });

  it("shows an inline error when there is nothing to save yet", async () => {
    const { onCapture, input } = setup();
    await userEvent.type(input, "Save this as a page.{Enter}");
    expect(onCapture).not.toHaveBeenCalled();
    expect(screen.getByTestId("composer-error")).toHaveTextContent("There's nothing to save yet.");
    expect(input).toHaveValue("Save this as a page.");
  });

  it("saves the last answer for 'save this'", async () => {
    const { onCapture, input } = setup({ lastAnswer: "The answer." });
    await userEvent.type(input, "save this{Enter}");
    expect(onCapture).toHaveBeenCalledWith("The answer.", "save this");
  });

  it("keeps the text when a save fails", async () => {
    const { input } = setup({ onCapture: vi.fn(async () => false) });
    await userEvent.type(input, "note: keep me{Enter}");
    expect(input).toHaveValue("note: keep me");
  });

  it("turns Send into Stop while an answer streams", async () => {
    const onStop = vi.fn();
    setup({ streaming: true, onStop });
    expect(screen.queryByTestId("ask-send")).toBeNull();
    await userEvent.click(screen.getByTestId("ask-stop"));
    expect(onStop).toHaveBeenCalled();
  });

  it("shows the length only near the limit", () => {
    const { input } = setup();
    fireEvent.change(input, { target: { value: "a".repeat(100) } });
    expect(screen.queryByTestId("composer-counter")).toBeNull();
    fireEvent.change(input, { target: { value: "a".repeat(2100) } });
    expect(screen.getByTestId("composer-counter")).toHaveTextContent("Too long: 2,100 / 2,000");
    expect(screen.getByTestId("ask-send")).toBeDisabled();
  });

  it("attaches a file through the hidden input", async () => {
    const { onAttach } = setup();
    const file = new File(["# Notes"], "notes.md", { type: "text/markdown" });
    await userEvent.upload(screen.getByTestId("composer-file"), file);
    expect(onAttach).toHaveBeenCalledWith(file);
  });

  it("disables attaching with the reason when saving is unavailable", () => {
    setup({ attachBlocked: "You have view-only access to this workspace." });
    expect(screen.getByTestId("composer-attach")).toBeDisabled();
    expect(screen.getByTestId("composer-attach")).toHaveAccessibleName(
      "Attach a file: You have view-only access to this workspace.",
    );
  });
});

describe("Composer: destructive tasks need a confirm", () => {
  it("shows the exact text with Start task / Cancel and starts only on click", async () => {
    const { onTask, input } = setup();
    await userEvent.type(input, "Delete my notes about pricing{Enter}");
    expect(onTask).not.toHaveBeenCalled();
    const row = screen.getByTestId("composer-confirm");
    expect(row).toHaveTextContent(CONFIRM_TASK);
    expect(screen.getByTestId("composer-confirm-text")).toHaveTextContent(
      "Delete my notes about pricing",
    );
    // Enter again is not a confirm.
    await userEvent.keyboard("{Enter}");
    expect(onTask).not.toHaveBeenCalled();
    await userEvent.click(screen.getByTestId("composer-confirm-start"));
    expect(onTask).toHaveBeenCalledWith(
      "Delete my notes about pricing",
      "Delete my notes about pricing",
    );
    expect(input).toHaveValue("");
    expect(screen.queryByTestId("composer-confirm")).toBeNull();
  });

  it("Cancel keeps the text and starts nothing; editing the text hides the confirm", async () => {
    const { onTask, input } = setup();
    await userEvent.type(input, "Rename the Atlas page to Atlas launch");
    await userEvent.click(screen.getByTestId("ask-send"));
    await userEvent.click(screen.getByTestId("composer-confirm-cancel"));
    expect(screen.queryByTestId("composer-confirm")).toBeNull();
    expect(input).toHaveValue("Rename the Atlas page to Atlas launch");
    expect(input).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(screen.getByTestId("composer-confirm")).toBeInTheDocument();
    await userEvent.type(input, "!");
    expect(screen.queryByTestId("composer-confirm")).toBeNull();
    expect(onTask).not.toHaveBeenCalled();
  });

  it("keeps saves and additive tasks one step", async () => {
    const { onTask, onCapture, input } = setup();
    await userEvent.type(input, "Create a page for the Q3 offsite{Enter}");
    expect(onTask).toHaveBeenCalledTimes(1);
    await userEvent.type(input, "Save: remove the old badge{Enter}");
    expect(onCapture).toHaveBeenCalledWith("remove the old badge", "Save: remove the old badge");
    expect(screen.queryByTestId("composer-confirm")).toBeNull();
  });

  it("keeps the text when the confirmed task fails", async () => {
    const { input } = setup({ onTask: vi.fn(async () => false) });
    await userEvent.type(input, "Delete my notes about pricing{Enter}");
    await userEvent.click(screen.getByTestId("composer-confirm-start"));
    expect(input).toHaveValue("Delete my notes about pricing");
    expect(screen.getByTestId("composer-confirm")).toBeInTheDocument();
  });
});

function confirmation(patch: Partial<VoiceConfirmationView> = {}): VoiceConfirmationView {
  return {
    utteranceId: "u1",
    transcript: "save: call Ana on fried egg",
    confirm: vi.fn(),
    answerInstead: vi.fn(),
    cancel: vi.fn(),
    ...patch,
  };
}

describe("Composer: spoken saves and tasks wait for a confirm", () => {
  const live: TalkState = { ...INITIAL_TALK_STATE, status: "live", phase: "listening" };

  it("shows what was heard, an editable field and the choices", async () => {
    const c = confirmation();
    setup({ voice: voice({ open: true, state: live, confirmation: c }) });
    expect(screen.getByTestId("voice-confirm")).toHaveAttribute("data-route", "capture");
    expect(screen.getByTestId("voice-confirm-question")).toHaveTextContent(VOICE_CONFIRM.capture);
    expect(screen.getByTestId("voice-confirm-heard")).toHaveTextContent(
      "Heard: save: call Ana on fried egg",
    );
    const field = screen.getByLabelText("Correct what Devasya heard");
    expect(field).toHaveValue("save: call Ana on fried egg");
    await userEvent.clear(field);
    await userEvent.type(field, "save: call Anna on Friday");
    await userEvent.click(screen.getByRole("button", { name: "Save as page" }));
    expect(c.confirm).toHaveBeenCalledWith("save: call Anna on Friday");
    expect(c.answerInstead).not.toHaveBeenCalled();
  });

  it("relabels the confirm button from the corrected text", async () => {
    const c = confirmation({ transcript: "save this as a page" });
    setup({ voice: voice({ open: true, state: live, confirmation: c }) });
    const field = screen.getByTestId("voice-confirm-input");
    await userEvent.clear(field);
    await userEvent.type(field, "Delete my notes about pricing");
    expect(screen.getByTestId("voice-confirm-run")).toHaveTextContent("Start task");
    await userEvent.clear(field);
    await userEvent.type(field, "what is RL");
    expect(screen.queryByTestId("voice-confirm-run")).toBeNull();
    expect(screen.getByTestId("voice-confirm-question")).toHaveTextContent(VOICE_CONFIRM.ask);
    await userEvent.keyboard("{Enter}");
    expect(c.answerInstead).toHaveBeenCalledWith("what is RL");
    expect(c.confirm).not.toHaveBeenCalled();
  });

  it("'Just answer it' and 'Cancel'", async () => {
    const c = confirmation();
    setup({ voice: voice({ open: true, state: live, confirmation: c }) });
    await userEvent.click(screen.getByTestId("voice-confirm-answer"));
    expect(c.answerInstead).toHaveBeenCalledWith("save: call Ana on fried egg");
    await userEvent.click(screen.getByTestId("voice-confirm-cancel"));
    expect(c.cancel).toHaveBeenCalled();
  });

  it("does not run while a save is already in progress", async () => {
    const c = confirmation();
    setup({ busy: true, voice: voice({ open: true, state: live, confirmation: c }) });
    expect(screen.getByTestId("voice-confirm-run")).toBeDisabled();
    await userEvent.type(screen.getByTestId("voice-confirm-input"), "{Enter}");
    expect(c.confirm).not.toHaveBeenCalled();
  });
});

describe("Composer voice", () => {
  it("starts voice from the mic when it is available", async () => {
    const v = voice();
    setup({ voice: v });
    await userEvent.click(screen.getByTestId("composer-mic"));
    expect(v.start).toHaveBeenCalled();
  });

  it("disables the mic with the server's reason when voice isn't set up", async () => {
    const v = voice({ available: false, reason: "No speech service is configured." });
    setup({ voice: v });
    const mic = screen.getByTestId("composer-mic");
    expect(mic).toHaveAttribute("aria-disabled", "true");
    expect(mic).toHaveAccessibleName(VOICE_NOT_SET_UP);
    await act(async () => mic.focus());
    expect(
      await screen.findAllByText(/Voice isn't set up on this server\. No speech service/),
    ).not.toHaveLength(0);
    await userEvent.click(mic);
    expect(v.start).not.toHaveBeenCalled();
  });

  it("shows a blocked-microphone message", () => {
    setup({
      voice: voice({ problem: "Microphone access is blocked. Allow it in your browser settings." }),
    });
    expect(screen.getByTestId("voice-problem")).toHaveTextContent(
      "Microphone access is blocked. Allow it in your browser settings.",
    );
  });

  it("replaces the text row with the voice bar while a session is open", async () => {
    const state: TalkState = {
      ...INITIAL_TALK_STATE,
      status: "live",
      phase: "speaking",
      currentTurnId: 1,
      partial: "what is on my",
      level: 0.4,
    };
    const v = voice({ open: true, state });
    setup({ voice: v });
    expect(screen.queryByTestId("composer-input")).toBeNull();
    expect(screen.getByTestId("voice-bar")).toHaveAttribute("data-phase", "speaking");
    expect(screen.getByTestId("voice-status")).toHaveTextContent("Speaking…");
    expect(screen.getByTestId("voice-partial")).toHaveTextContent("what is on my");
    expect(screen.getByRole("meter", { name: "Microphone level" })).toHaveAttribute(
      "aria-valuenow",
      "40",
    );
    await userEvent.click(screen.getByTestId("voice-stop-speaking"));
    expect(v.stopSpeaking).toHaveBeenCalled();
    await userEvent.click(screen.getByTestId("voice-end"));
    expect(v.end).toHaveBeenCalled();
  });

  it("labels listening and thinking", () => {
    setup({
      voice: voice({
        open: true,
        state: { ...INITIAL_TALK_STATE, status: "live", phase: "thinking" },
      }),
    });
    expect(screen.getByTestId("voice-status")).toHaveTextContent("Thinking…");
  });
});
