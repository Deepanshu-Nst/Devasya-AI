import { Network } from "lucide-react";
import type { Metadata } from "next";

import { FeatureScaffold } from "@/components/feature-scaffold";

export const metadata: Metadata = { title: "Knowledge Graph" };

export default function GraphPage() {
  return (
    <FeatureScaffold
      title="Knowledge Graph"
      summary="See how people, projects, decisions and notes connect."
      icon={Network}
      milestone="M7"
      emptyTitle="No graph yet"
      emptyDescription="The graph is not built yet. It will be derived from entities and links extracted from your content."
      planned={[
        "Entities and relations extracted from pages",
        "Interactive graph view with filters",
        "Backlinks surfaced on each page",
      ]}
    />
  );
}
