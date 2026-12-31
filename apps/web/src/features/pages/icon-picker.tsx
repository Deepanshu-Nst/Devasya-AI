"use client";

import { SmilePlus } from "lucide-react";
import { useState } from "react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@devasya/ui/components/dropdown-menu";
import { cn } from "@devasya/ui/lib/utils";

/** A small built-in set: enough to mark pages at a glance without an emoji library. */
// prettier-ignore
export const PAGE_ICONS = [
  "📄", "📝", "📌", "📎", "📁", "📚", "📖", "🗂️",
  "✅", "☑️", "📋", "🗓️", "⏰", "🎯", "🚀", "⭐",
  "💡", "🧠", "🔍", "🧪", "⚙️", "🛠️", "🧩", "🔒",
  "📈", "📊", "💰", "🧾", "🏷️", "📦", "🛒", "🏁",
  "💬", "📣", "✉️", "🤝", "👋", "👥", "🙂", "🎉",
  "🏠", "🏢", "🌍", "✈️", "🗺️", "🌱", "🔥", "❤️",
  "🍕", "☕", "🎨", "🎵", "📷", "🎬", "🏃", "🧘",
] as const;

export function IconPicker({
  icon,
  disabled,
  onSelect,
}: {
  icon: string | null;
  disabled?: boolean;
  onSelect: (icon: string | null) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild disabled={disabled}>
        {icon ? (
          <button
            type="button"
            aria-label="Change page icon"
            className="hover:bg-muted focus-visible:ring-ring flex size-[4.5rem] items-center justify-center rounded-xl text-[3.25rem] leading-none transition-colors outline-none focus-visible:ring-2"
          >
            <span aria-hidden="true">{icon}</span>
          </button>
        ) : (
          <button
            type="button"
            data-open={open || undefined}
            className="text-subtle-foreground hover:bg-muted hover:text-foreground focus-visible:ring-ring flex h-7 items-center gap-1.5 rounded-md px-2 text-sm opacity-0 transition-[opacity,color,background-color] outline-none group-focus-within/header:opacity-100 group-hover/header:opacity-100 focus-visible:opacity-100 focus-visible:ring-2 data-open:opacity-100 pointer-coarse:opacity-100"
          >
            <SmilePlus className="size-4" aria-hidden="true" />
            Add icon
          </button>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" sideOffset={6} className="w-[18.5rem] p-2">
        <div className="flex items-center justify-between">
          <DropdownMenuLabel className="text-muted-foreground px-1 py-1 text-xs">
            Page icon
          </DropdownMenuLabel>
          {icon ? (
            <DropdownMenuItem
              onSelect={() => onSelect(null)}
              className="text-muted-foreground h-6 px-2 py-0 text-xs"
            >
              Remove
            </DropdownMenuItem>
          ) : null}
        </div>
        <DropdownMenuSeparator className="mx-0 mb-1.5" />
        <div role="group" aria-label="Emoji" className="grid grid-cols-8 gap-0.5">
          {PAGE_ICONS.map((emoji) => (
            <DropdownMenuItem
              key={emoji}
              aria-label={`Use ${emoji}`}
              onSelect={() => onSelect(emoji)}
              className={cn(
                "flex size-8 items-center justify-center p-0 text-xl leading-none",
                emoji === icon && "bg-accent-subtle",
              )}
            >
              {emoji}
            </DropdownMenuItem>
          ))}
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
