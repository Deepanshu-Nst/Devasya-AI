import { FileText } from "lucide-react";
import type { Metadata } from "next";

import { FeatureScaffold } from "@/components/feature-scaffold";

export const metadata: Metadata = { title: "Pages" };

export default function PagesPage() {
  return (
    <FeatureScaffold
      title="Pages"
      summary="Your notes and documents, organised in a page tree."
      icon={FileText}
      milestone="M2"
      emptyTitle="No pages yet"
      emptyDescription="The block editor is not built yet. Pages will open in a BlockNote editor with real-time collaboration."
      planned={[
        "BlockNote block editor behind a typed editor boundary",
        "Yjs documents synced through a Hocuspocus collaboration server",
        "Nested page tree in the sidebar",
      ]}
    />
  );
}
