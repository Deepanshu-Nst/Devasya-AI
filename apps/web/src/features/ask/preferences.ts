"use client";

import { useCallback, useSyncExternalStore } from "react";

import type { AskMode, AskStyle } from "@/lib/api/ask";

/** Answer options chosen in the chat, kept per browser. */
export interface AskPreferences {
  mode: AskMode;
  style: AskStyle;
  webSearch: boolean;
}

export const DEFAULT_PREFERENCES: AskPreferences = {
  mode: "auto",
  style: "default",
  webSearch: false,
};

export const PREFERENCES_STORAGE_KEY = "devasya.ask.preferences";

export const MODE_OPTIONS: readonly { value: AskMode; label: string; description: string }[] = [
  { value: "auto", label: "Auto", description: "Decides how long to think for each question" },
  { value: "fast", label: "Fast", description: "Quick answers for everyday questions" },
  { value: "deep", label: "Deep reasoning", description: "Thinks longer for harder problems" },
];

export const STYLE_OPTIONS: readonly { value: AskStyle; label: string; description: string }[] = [
  { value: "default", label: "Default", description: "Balanced answers" },
  { value: "concise", label: "Concise", description: "Short and to the point" },
  { value: "formal", label: "Formal", description: "Clear, professional tone" },
  { value: "explanatory", label: "Explanatory", description: "Step by step, with examples" },
];

const MODES = new Set<string>(MODE_OPTIONS.map((o) => o.value));
const STYLES = new Set<string>(STYLE_OPTIONS.map((o) => o.value));

/** Stored JSON to preferences; anything unknown or malformed falls back to the default. */
export function parsePreferences(raw: string | null): AskPreferences {
  if (!raw) return DEFAULT_PREFERENCES;
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return DEFAULT_PREFERENCES;
  }
  if (!value || typeof value !== "object") return DEFAULT_PREFERENCES;
  const v = value as Record<string, unknown>;
  return {
    mode: typeof v.mode === "string" && MODES.has(v.mode) ? (v.mode as AskMode) : "auto",
    style: typeof v.style === "string" && STYLES.has(v.style) ? (v.style as AskStyle) : "default",
    webSearch: v.webSearch === true,
  };
}

const listeners = new Set<() => void>();
let cache: { raw: string | null; value: AskPreferences } | null = null;

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/** The current preferences (a stable object until they change). */
export function readPreferences(): AskPreferences {
  const raw = storage()?.getItem(PREFERENCES_STORAGE_KEY) ?? null;
  if (cache && cache.raw === raw) return cache.value;
  cache = { raw, value: parsePreferences(raw) };
  return cache.value;
}

export function writePreferences(patch: Partial<AskPreferences>): void {
  const next = { ...readPreferences(), ...patch };
  try {
    storage()?.setItem(PREFERENCES_STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Storage full or blocked: the choice lasts for this page only.
    cache = { raw: cache?.raw ?? null, value: next };
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  const onStorage = (event: StorageEvent) => {
    if (event.key === PREFERENCES_STORAGE_KEY) listener();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

const serverSnapshot = () => DEFAULT_PREFERENCES;

/** Mode, writing style and web search, persisted in localStorage and shared across tabs. */
export function useAskPreferences(): [AskPreferences, (patch: Partial<AskPreferences>) => void] {
  const value = useSyncExternalStore(subscribe, readPreferences, serverSnapshot);
  const update = useCallback((patch: Partial<AskPreferences>) => writePreferences(patch), []);
  return [value, update];
}
