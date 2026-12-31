import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

/** Knows the custom font sizes from the theme, so `text-prose` is not merged as a colour. */
const twMerge = extendTailwindMerge({
  extend: { theme: { text: ["2xs", "prose", "display"] } },
});

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
