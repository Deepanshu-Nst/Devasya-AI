"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { useEffect } from "react";

import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@devasya/ui/components/command";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@devasya/ui/components/dialog";

import { navItemsForRole } from "@/features/shell/nav-config";
import { useOptionalWorkspaceState } from "@/features/workspace/workspace-provider";
import { useUiStore } from "@/stores/ui-store";

const THEME_COMMANDS = [
  { value: "light", label: "Switch to light theme", icon: Sun },
  { value: "dark", label: "Switch to dark theme", icon: Moon },
  { value: "system", label: "Use system theme", icon: Monitor },
] as const;

export function CommandPalette() {
  const open = useUiStore((state) => state.paletteOpen);
  const setOpen = useUiStore((state) => state.setPaletteOpen);
  const togglePalette = useUiStore((state) => state.togglePalette);
  const router = useRouter();
  const { setTheme } = useTheme();
  const workspace = useOptionalWorkspaceState();
  const navItems = navItemsForRole(workspace?.status === "ready" ? workspace.workspace.role : null);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key.toLowerCase() === "k" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        togglePalette();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [togglePalette]);

  function run(action: () => void) {
    setOpen(false);
    action();
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent
        showCloseButton={false}
        className="top-[20%] translate-y-0 gap-0 overflow-hidden p-0 sm:max-w-xl"
      >
        <DialogTitle className="sr-only">Command palette</DialogTitle>
        <DialogDescription className="sr-only">
          Jump to a section or change the theme.
        </DialogDescription>
        <Command label="Command palette">
          <CommandInput placeholder="Type a command or search…" />
          <CommandList>
            <CommandEmpty>No matching commands.</CommandEmpty>
            <CommandGroup heading="Navigate">
              {navItems.map((item) => (
                <CommandItem
                  key={item.id}
                  value={`Go to ${item.label}`}
                  keywords={[item.description]}
                  onSelect={() => run(() => router.push(item.href))}
                >
                  <item.icon aria-hidden="true" />
                  Go to {item.label}
                </CommandItem>
              ))}
            </CommandGroup>
            <CommandGroup heading="Theme">
              {THEME_COMMANDS.map((command) => (
                <CommandItem
                  key={command.value}
                  value={command.label}
                  onSelect={() => run(() => setTheme(command.value))}
                >
                  <command.icon aria-hidden="true" />
                  {command.label}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </DialogContent>
    </Dialog>
  );
}
