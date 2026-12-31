"use client";

import { Monitor, Moon, Sun, type LucideIcon } from "lucide-react";
import { useTheme } from "next-themes";

import { Button } from "@devasya/ui/components/button";

import { useMounted } from "@/hooks/use-client-snapshot";

const OPTIONS: readonly { value: string; label: string; icon: LucideIcon }[] = [
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
  { value: "system", label: "System", icon: Monitor },
];

export function ThemeSetting() {
  const { theme, setTheme } = useTheme();
  const mounted = useMounted();

  return (
    <div
      role="group"
      aria-label="Theme"
      className="bg-surface-muted inline-flex w-fit flex-wrap gap-1 rounded-xl border p-1"
    >
      {OPTIONS.map((option) => {
        const selected = mounted && theme === option.value;
        return (
          <Button
            key={option.value}
            variant={selected ? "outline" : "ghost"}
            size="sm"
            className={
              selected
                ? "text-foreground [&_svg]:text-accent border-transparent shadow-sm"
                : "text-muted-foreground hover:bg-surface/70"
            }
            aria-pressed={selected}
            onClick={() => setTheme(option.value)}
          >
            <option.icon aria-hidden="true" />
            {option.label}
          </Button>
        );
      })}
    </div>
  );
}
