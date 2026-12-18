import { Database } from "lucide-react";
import type { Metadata } from "next";

import { FeatureScaffold } from "@/components/feature-scaffold";

export const metadata: Metadata = { title: "Databases" };

export default function DatabasesPage() {
  return (
    <FeatureScaffold
      title="Databases"
      summary="Structured collections of items with properties."
      icon={Database}
      milestone="M2"
      emptyTitle="No databases yet"
      emptyDescription="Databases are not built yet. They will hold typed properties and offer several views over the same items."
      planned={[
        "Table, board and calendar views over one collection",
        "Typed properties with validation",
        "Items that can also be opened as pages",
      ]}
    />
  );
}
