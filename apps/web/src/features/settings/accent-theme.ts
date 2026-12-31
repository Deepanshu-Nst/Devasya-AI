/**
 * Accent themes: a hue pair applied as `data-accent` on <html> (see the design note in
 * packages/ui globals.css). Stored in this browser next to next-themes' light/dark setting.
 * No React here, so the root layout (a server component) can import the init script.
 */

export const ACCENT_STORAGE_KEY = "devasya-accent";
export const ACCENT_EVENT = "devasya-accent-change";

export interface AccentTheme {
  value: "aurora" | "ember" | "ocean" | "graphite";
  label: string;
  description: string;
  /** Hues and chroma of the two gradient stops, for the preview swatch. */
  swatch: { h1: number; h2: number; c: number };
}

export type AccentValue = AccentTheme["value"];

export const DEFAULT_ACCENT: AccentValue = "aurora";

export const ACCENTS: readonly AccentTheme[] = [
  {
    value: "aurora",
    label: "Aurora",
    description: "Violet to cyan",
    swatch: { h1: 285, h2: 195, c: 0.19 },
  },
  {
    value: "ember",
    label: "Ember",
    description: "Coral to rose",
    swatch: { h1: 32, h2: 355, c: 0.18 },
  },
  {
    value: "ocean",
    label: "Ocean",
    description: "Blue to teal",
    swatch: { h1: 250, h2: 185, c: 0.16 },
  },
  {
    value: "graphite",
    label: "Graphite",
    description: "Quiet steel",
    swatch: { h1: 265, h2: 235, c: 0.04 },
  },
];

export function isAccent(value: unknown): value is AccentValue {
  return ACCENTS.some((accent) => accent.value === value);
}

/** Sets the attribute (the default theme removes it) and stores the choice. */
export function applyAccent(value: AccentValue): void {
  const root = document.documentElement;
  if (value === DEFAULT_ACCENT) delete root.dataset.accent;
  else root.dataset.accent = value;
  try {
    localStorage.setItem(ACCENT_STORAGE_KEY, value);
  } catch {
    // Storage can be unavailable (private mode); the choice then lasts for this page.
  }
  window.dispatchEvent(new Event(ACCENT_EVENT));
}

/** The accent shown now, from the attribute the init script (or `applyAccent`) set. */
export function currentAccent(): AccentValue {
  const value = document.documentElement.dataset.accent;
  return isAccent(value) ? value : DEFAULT_ACCENT;
}

/**
 * Runs before first paint (inline, with the CSP nonce) so a stored accent never flashes the
 * default. Mirrors `applyAccent`; unknown values are ignored.
 */
export const ACCENT_INIT_SCRIPT = `(function(){try{var v=localStorage.getItem(${JSON.stringify(
  ACCENT_STORAGE_KEY,
)});if(${JSON.stringify(ACCENTS.map((a) => a.value).filter((v) => v !== DEFAULT_ACCENT))}.indexOf(v)>-1)document.documentElement.dataset.accent=v}catch(e){}})()`;
