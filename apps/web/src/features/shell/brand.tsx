import Link from "next/link";

import { BrandMark } from "@devasya/ui/components/brand-mark";

export function Brand({ collapsed = false }: { collapsed?: boolean }) {
  return (
    <Link
      href="/ask"
      aria-label="Devasya home"
      className="group focus-visible:ring-ring flex items-center gap-2.5 rounded-lg px-1.5 py-1 text-[0.9375rem] font-semibold tracking-tight outline-none focus-visible:ring-2"
    >
      <span className="relative flex shrink-0">
        {/* A soft halo in the brand colours wakes up on hover. */}
        <span
          aria-hidden="true"
          className="bg-brand-gradient absolute -inset-1 rounded-[10px] opacity-0 blur-md transition-opacity duration-300 group-hover:opacity-50"
        />
        <BrandMark className="ease-spring relative size-6 drop-shadow-sm transition-transform duration-300 group-hover:-rotate-6 group-active:scale-95" />
      </span>
      {collapsed ? null : <span>Devasya</span>}
    </Link>
  );
}
