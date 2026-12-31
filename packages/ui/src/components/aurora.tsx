import type * as React from "react";

import { cn } from "../lib/utils";

/**
 * Soft, drifting brand light behind a hero area. Decorative only: hidden from assistive
 * technology, ignores the pointer and stands still under prefers-reduced-motion.
 * Place it inside a `relative` parent; content above it needs `relative` too.
 */
export function Aurora({ className, ...props }: Omit<React.ComponentProps<"div">, "children">) {
  return (
    <div aria-hidden="true" className={cn("aurora", className)} {...props}>
      <span className="aurora-blob top-[8%] left-[18%] h-[55%] w-[45%]" />
      <span className="aurora-blob top-[22%] right-[14%] h-[50%] w-[40%]" />
      <span className="aurora-blob bottom-[4%] left-[38%] h-[40%] w-[34%]" />
    </div>
  );
}
