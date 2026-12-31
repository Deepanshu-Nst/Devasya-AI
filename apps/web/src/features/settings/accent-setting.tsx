"use client";

import { Check } from "lucide-react";
import { useSyncExternalStore } from "react";

import { cn } from "@devasya/ui/lib/utils";

import {
  ACCENT_EVENT,
  ACCENT_STORAGE_KEY,
  ACCENTS,
  applyAccent,
  currentAccent,
} from "./accent-theme";

function subscribe(onChange: () => void): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.key !== ACCENT_STORAGE_KEY) return;
    // Another tab changed it: follow along.
    const root = document.documentElement;
    const next = ACCENTS.find((accent) => accent.value === event.newValue);
    if (next && next.value !== "aurora") root.dataset.accent = next.value;
    else delete root.dataset.accent;
    onChange();
  };
  window.addEventListener(ACCENT_EVENT, onChange);
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(ACCENT_EVENT, onChange);
    window.removeEventListener("storage", onStorage);
  };
}

/** The current accent theme; null during SSR and hydration. */
export function useAccent() {
  return useSyncExternalStore(subscribe, currentAccent, () => null);
}

/** Accent theme presets, each with a preview of its gradient. */
export function AccentSetting() {
  const accent = useAccent();
  return (
    <div role="group" aria-label="Accent" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {ACCENTS.map((option) => {
        const selected = accent === option.value;
        const { h1, h2, c } = option.swatch;
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={selected}
            data-testid={`accent-${option.value}`}
            onClick={() => applyAccent(option.value)}
            className={cn(
              "group bg-surface focus-visible:ring-ring flex items-center gap-3 rounded-xl border p-2.5 text-left transition-[border-color,box-shadow,background-color] duration-150 outline-none focus-visible:ring-2",
              selected
                ? "border-accent/60 shadow-glow"
                : "hover:border-border-strong hover:bg-surface-muted",
            )}
          >
            <span
              aria-hidden="true"
              className="relative flex size-8 shrink-0 items-center justify-center rounded-lg shadow-xs transition-transform duration-200 group-hover:scale-105"
              style={{
                backgroundImage: `linear-gradient(135deg, oklch(0.6 ${c} ${h1}), oklch(0.7 ${c * 0.85} ${h2}))`,
              }}
            >
              {selected ? (
                <Check className="animate-pop size-4 text-white" strokeWidth={2.5} />
              ) : null}
            </span>
            <span className="flex min-w-0 flex-col">
              <span className="text-sm font-medium">{option.label}</span>
              <span className="text-muted-foreground truncate text-xs">{option.description}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}
