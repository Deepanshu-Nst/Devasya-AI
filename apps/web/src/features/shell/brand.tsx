import Link from "next/link";

export function Brand({ collapsed = false }: { collapsed?: boolean }) {
  return (
    <Link
      href="/inbox"
      aria-label="Devasya home"
      className="flex items-center gap-2 rounded-md px-1.5 text-sm font-semibold tracking-tight"
    >
      <span
        aria-hidden="true"
        className="bg-primary text-primary-foreground flex size-6 shrink-0 items-center justify-center rounded-md text-xs font-bold"
      >
        D
      </span>
      {collapsed ? null : <span>Devasya</span>}
    </Link>
  );
}
