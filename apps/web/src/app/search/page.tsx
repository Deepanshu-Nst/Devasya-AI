import { Search } from "lucide-react";
import type { Metadata } from "next";

import { FeatureScaffold } from "@/components/feature-scaffold";

export const metadata: Metadata = { title: "Search" };

export default function SearchPage() {
  return (
    <FeatureScaffold
      title="Search"
      summary="Ask questions about your workspace and get answers you can verify."
      icon={Search}
      milestone="M3"
      emptyTitle="Search is not available yet"
      emptyDescription="Retrieval is not built yet. Search will combine keyword and semantic retrieval and cite the notes behind each answer."
      planned={[
        "Hybrid keyword and vector retrieval with reranking",
        "Answers with citations that link back to sources",
        "Evaluation of retrieval quality",
      ]}
    />
  );
}
