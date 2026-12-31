/**
 * The selected sidebar entry: a short gradient bar. `edge` puts it flush with the sidebar's
 * edge (the sidebar has 10px padding); `inset` keeps it inside a scrolling list that clips.
 */
export function activeIndicator(position: "edge" | "inset" = "edge"): string {
  return [
    "before:bg-brand-gradient before:animate-scale-in before:absolute before:w-[3px] before:content-['']",
    position === "edge"
      ? "before:inset-y-1.5 before:-left-2.5 before:rounded-r-full"
      : "before:inset-y-2 before:left-0.5 before:rounded-full",
  ].join(" ");
}
