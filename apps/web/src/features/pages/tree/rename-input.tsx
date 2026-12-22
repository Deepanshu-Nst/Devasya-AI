"use client";

import { useRef } from "react";

export function RenameInput({
  initial,
  onCommit,
  onCancel,
}: {
  initial: string;
  onCommit: (title: string) => void;
  onCancel: () => void;
}) {
  // Enter/Escape unmount the input, which blurs it; `done` stops blur from committing twice.
  const done = useRef(false);
  const finish = (commit: boolean, value: string) => {
    if (done.current) return;
    done.current = true;
    if (commit) onCommit(value);
    else onCancel();
  };
  return (
    <input
      aria-label="Page title"
      defaultValue={initial}
      maxLength={500}
      autoFocus
      onFocus={(event) => event.currentTarget.select()}
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => {
        event.stopPropagation();
        if (event.key === "Enter") finish(true, event.currentTarget.value);
        else if (event.key === "Escape") finish(false, "");
      }}
      onBlur={(event) => finish(true, event.currentTarget.value)}
      className="bg-background ring-ring h-6 min-w-0 flex-1 rounded-sm px-1 text-sm ring-1 outline-none"
    />
  );
}
