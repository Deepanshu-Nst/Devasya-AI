"use client";

import { ChevronDown } from "lucide-react";

import type { AskMode } from "@/lib/api/ask";

import { ChoiceMenu } from "./choice-menu";
import { MODE_OPTIONS } from "./preferences";

/** The model and mode switcher at the top left of the chat: Auto, Fast or Deep reasoning. */
export function ModePicker({
  value,
  onChange,
}: {
  value: AskMode;
  onChange: (value: AskMode) => void;
}) {
  const current = MODE_OPTIONS.find((o) => o.value === value) ?? MODE_OPTIONS[0]!;
  return (
    <ChoiceMenu
      label="Answer mode"
      value={value}
      options={MODE_OPTIONS}
      onChange={onChange}
      testId="mode-picker"
      triggerClassName="text-foreground hover:bg-muted aria-expanded:bg-muted focus-visible:ring-ring inline-flex h-9 items-center gap-1.5 rounded-full px-3 text-[0.9375rem] font-medium transition-colors outline-none focus-visible:ring-2"
    >
      <span>Devasya</span>
      <span className="text-muted-foreground font-normal">{current.label}</span>
      <ChevronDown className="text-muted-foreground size-4" aria-hidden="true" />
    </ChoiceMenu>
  );
}
