import type { Metadata } from "next";
import type { ReactNode } from "react";

import { AskWorkspace } from "@/features/ask/ask-workspace";

export const metadata: Metadata = { title: "Ask" };

// The workspace UI lives in the layout so the stream persists across /ask -> /ask/<id>.
export default function AskLayout({ children }: { children: ReactNode }) {
  return <AskWorkspace>{children}</AskWorkspace>;
}
