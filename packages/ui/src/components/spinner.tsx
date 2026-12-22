import { Loader2 } from "lucide-react";
import type * as React from "react";

import { cn } from "../lib/utils";

export function Spinner({
  className,
  label = "Loading",
  ...props
}: Omit<React.ComponentProps<"span">, "children"> & { label?: string }) {
  return (
    <span role="status" className={cn("inline-flex", className)} {...props}>
      <Loader2 className="size-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
      <span className="sr-only">{label}</span>
    </span>
  );
}
