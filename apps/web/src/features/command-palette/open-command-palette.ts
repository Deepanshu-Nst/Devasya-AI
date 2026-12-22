import { useUiStore } from "@/stores/ui-store";

/** Opens the ⌘K palette (search, navigation and actions) from anywhere, e.g. a nav item. */
export function openCommandPalette(): void {
  useUiStore.getState().setPaletteOpen(true);
}
