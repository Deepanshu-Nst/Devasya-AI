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
      milestone="M7"
      emptyTitle="No brief yet"
      emptyDescription="Briefs are not built yet. Once content and background jobs exist, a brief will be generated each day."
      planned={[
        "Changes since your last visit, with sources",
        "Open decisions and upcoming deadlines",
        "Delivered on a schedule you choose",
      ]}
    />
  );
}
