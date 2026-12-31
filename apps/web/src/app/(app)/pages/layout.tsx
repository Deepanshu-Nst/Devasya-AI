import type { ReactNode } from "react";

import { PagesLayout } from "@/features/pages/pages-layout";

export default function PagesSectionLayout({ children }: { children: ReactNode }) {
  return <PagesLayout>{children}</PagesLayout>;
}
