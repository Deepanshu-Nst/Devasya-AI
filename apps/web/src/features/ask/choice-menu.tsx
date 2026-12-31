"use client";

import { Check } from "lucide-react";
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { cn } from "@devasya/ui/lib/utils";

export interface ChoiceOption<T extends string> {
  value: T;
  label: string;
  description?: string;
}

/**
 * A small single-choice menu (menu button + `menuitemradio` items). Local to the chat so it
 * can open upwards from the composer and stay light. Escape, Tab and a click elsewhere close
 * it; arrow keys, Home and End move between choices.
 */
export function ChoiceMenu<T extends string>({
  label,
  value,
  options,
  onChange,
  side = "bottom",
  align = "start",
  triggerClassName,
  triggerLabel,
  children,
  testId,
  disabled = false,
}: {
  /** Accessible name of the menu. */
  label: string;
  value: T;
  options: readonly ChoiceOption<T>[];
  onChange: (value: T) => void;
  side?: "top" | "bottom";
  align?: "start" | "end";
  triggerClassName?: string;
  /** Accessible name of the trigger (defaults to "<label>: <current choice>"). */
  triggerLabel?: string;
  /** Visible trigger content. */
  children: ReactNode;
  testId?: string;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const wrapper = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const items = useRef<(HTMLButtonElement | null)[]>([]);
  const menuId = useId();
  const current = options.find((o) => o.value === value) ?? options[0]!;

  useEffect(() => {
    if (!open) return;
    const index = Math.max(
      0,
      options.findIndex((o) => o.value === value),
    );
    items.current[index]?.focus();
    const onPointer = (event: PointerEvent | MouseEvent) => {
      if (!wrapper.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("mousedown", onPointer);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("mousedown", onPointer);
    };
    // Focus the checked item only when the menu opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  function close(focusTrigger: boolean) {
    setOpen(false);
    if (focusTrigger) trigger.current?.focus();
  }

  function choose(next: T) {
    onChange(next);
    close(true);
  }

  function onMenuKey(event: KeyboardEvent<HTMLDivElement>) {
    const list = items.current.filter(Boolean) as HTMLButtonElement[];
    const at = list.indexOf(document.activeElement as HTMLButtonElement);
    const move = (to: number) => {
      event.preventDefault();
      list[(to + list.length) % list.length]?.focus();
    };
    if (event.key === "ArrowDown") move(at + 1);
    else if (event.key === "ArrowUp") move(at - 1);
    else if (event.key === "Home") move(0);
    else if (event.key === "End") move(list.length - 1);
    else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
    } else if (event.key === "Tab") close(false);
  }

  return (
    <div ref={wrapper} className="relative inline-flex">
      <button
        ref={trigger}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={triggerLabel ?? `${label}: ${current.label}`}
        data-testid={testId}
        data-value={value}
        disabled={disabled}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            setOpen(true);
          }
        }}
        className={triggerClassName}
      >
        {children}
      </button>
      {open ? (
        <div
          id={menuId}
          role="menu"
          aria-label={label}
          data-testid={testId ? `${testId}-menu` : undefined}
          onKeyDown={onMenuKey}
          className={cn(
            "bg-popover text-popover-foreground shadow-popover animate-in fade-in-0 zoom-in-95 absolute z-50 flex w-72 max-w-[calc(100vw-2rem)] flex-col rounded-xl border p-1 font-sans duration-150",
            side === "top" ? "bottom-full mb-2" : "top-full mt-1.5",
            align === "start" ? "left-0" : "right-0",
          )}
        >
          {options.map((option, index) => {
            const checked = option.value === value;
            return (
              <button
                key={option.value}
                ref={(el) => {
                  items.current[index] = el;
                }}
                type="button"
                role="menuitemradio"
                aria-checked={checked}
                tabIndex={-1}
                data-value={option.value}
                onClick={() => choose(option.value)}
                className="hover:bg-muted focus-visible:bg-muted flex w-full items-start gap-3 rounded-lg px-3 py-2 text-left outline-none"
              >
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="text-sm font-medium">{option.label}</span>
                  {option.description ? (
                    <span className="text-muted-foreground text-xs">{option.description}</span>
                  ) : null}
                </span>
                <Check
                  aria-hidden="true"
                  className={cn("mt-0.5 size-4 shrink-0", checked ? "opacity-100" : "opacity-0")}
                />
              </button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
