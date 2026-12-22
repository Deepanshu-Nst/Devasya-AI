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
      message="Databases aren't available yet."
    />
  );
}
