import type { Metadata } from "next";

import { ResponsibleAiView } from "@/features/responsible-ai/responsible-ai-view";

export const metadata: Metadata = { title: "Responsible AI" };

export default function ResponsibleAiPage() {
  return <ResponsibleAiView />;
}
