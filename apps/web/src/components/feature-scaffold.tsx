import { FileText, type LucideIcon } from "lucide-react";
import Link from "next/link";

import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";

import { PageHeader } from "@/components/page-header";

export interface FeatureScaffoldProps {
  title: string;
  summary: string;
  icon: LucideIcon;
  /** Plain statement that the feature is not available, e.g. "Databases aren't available yet." */
  message: string;
}

/** Neutral page for a route whose feature is not available. Shows no fake data. */
export function FeatureScaffold({ title, summary, icon, message }: FeatureScaffoldProps) {
  return (
    <div className="mx-auto w-full max-w-3xl">
      <PageHeader title={title} description={summary} />
      <EmptyState
        icon={icon}
        title={message}
        description="Use Pages for now."
        actions={
          <Button asChild variant="outline">
            <Link href="/pages">
              <FileText aria-hidden="true" />
              Go to Pages
            </Link>
          </Button>
        }
      />
    </div>
  );
}
