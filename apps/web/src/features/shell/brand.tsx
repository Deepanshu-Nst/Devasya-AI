import Link from "next/link";

import { BrandMark } from "@devasya/ui/components/brand-mark";

/** The wordmark: an ink "D" tile and "Devasya" in the serif. Links home. */
export function Brand({ collapsed = false }: { collapsed?: boolean }) {
  return (
    <Link
      href="/ask"
      aria-label="Devasya home"
      className="focus-visible:ring-ring flex items-center gap-2 rounded-lg px-1.5 py-1 outline-none focus-visible:ring-2"
    >
      <BrandMark className="size-6" />
      {collapsed ? null : (
        <span className="font-serif text-[1.0625rem] leading-none font-semibold tracking-[-0.01em]">
          Devasya
        </span>
      )}
    </Link>
  );
}
