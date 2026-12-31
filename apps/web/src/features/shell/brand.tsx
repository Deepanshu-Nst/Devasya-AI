import Link from "next/link";

export function Brand({ collapsed = false }: { collapsed?: boolean }) {
  return (
    <Link
      href="/ask"
      aria-label="Devasya home"
      className="focus-visible:ring-ring flex items-center gap-2.5 rounded-lg px-1.5 py-1 text-[0.9375rem] font-semibold tracking-tight outline-none focus-visible:ring-2"
    >
      {/* The mark: an ink tile with an indigo corner, Devasya's one accent. */}
      <span
        aria-hidden="true"
        className="bg-primary text-primary-foreground relative flex size-6 shrink-0 items-center justify-center overflow-hidden rounded-[7px] text-[0.8125rem] font-bold shadow-xs"
      >
        D
        <span className="bg-accent absolute -top-1 -right-1 size-2.5 rounded-full" />
      </span>
      {collapsed ? null : <span>Devasya</span>}
    </Link>
  );
}
