import type { Metadata } from "next";

import { DelegateHome } from "@/features/delegate/delegate-home";

export const metadata: Metadata = { title: "Delegate" };

export default function DelegatePage() {
  return <DelegateHome />;
}
