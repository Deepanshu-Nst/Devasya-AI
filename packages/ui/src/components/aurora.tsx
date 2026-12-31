import type * as React from "react";

import { cn } from "../lib/utils";

/**
 * @deprecated The decorative aurora backdrop was removed from the design. This renders an
 * empty, hidden element so existing markup keeps working; remove usages when convenient.
 */
export function Aurora({ className, ...props }: Omit<React.ComponentProps<"div">, "children">) {
  return <div aria-hidden="true" className={cn("aurora", className)} {...props} />;
}
