"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export type SaveState = "idle" | "pending" | "saving" | "saved" | "error";

/**
 * Debounced autosave for a text field. `onSave` is called once typing pauses for
 * `delayMs`; the latest value always wins. `flush` saves immediately (blur, unmount).
 */
export function useDebouncedSave(
  onSave: (value: string) => Promise<unknown>,
  delayMs = 600,
): { state: SaveState; schedule: (value: string) => void; flush: () => void } {
  const [state, setState] = useState<SaveState>("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latest = useRef<string | null>(null);
  const saveRef = useRef(onSave);
  useEffect(() => {
    saveRef.current = onSave;
  });

  const run = useCallback(async () => {
    timer.current = null;
    const value = latest.current;
    if (value === null) return;
    latest.current = null;
    setState("saving");
    try {
      await saveRef.current(value);
      setState((current) => (latest.current === null && current === "saving" ? "saved" : current));
    } catch {
      setState("error");
    }
  }, []);

  const schedule = useCallback(
    (value: string) => {
      latest.current = value;
      setState("pending");
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => void run(), delayMs);
    },
    [delayMs, run],
  );

  const flush = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    void run();
  }, [run]);

  useEffect(
    () => () => {
      // Save pending edits when leaving the page.
      if (timer.current) {
        clearTimeout(timer.current);
        void run();
      }
    },
    [run],
  );

  return { state, schedule, flush };
}
