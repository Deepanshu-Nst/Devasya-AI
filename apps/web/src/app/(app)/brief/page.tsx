import { CalendarDays } from "lucide-react";
import type { Metadata } from "next";

import { FeatureScaffold } from "@/components/feature-scaffold";

export const metadata: Metadata = { title: "Daily Brief" };

export default function BriefPage() {
  return (
    <FeatureScaffold
      title="Daily Brief"
      summary="A short summary of what changed and what needs attention."
      icon={CalendarDays}
      message="The daily brief isn't available yet."
    />
  );
}
