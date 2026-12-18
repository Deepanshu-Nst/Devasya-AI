import type { LucideIcon } from "lucide-react";

import { EmptyState } from "@devasya/ui/components/empty-state";

import { PageHeader } from "@/components/page-header";

export interface FeatureScaffoldProps {
  title: string;
  summary: string;
  icon: LucideIcon;
  milestone: string;
  emptyTitle: string;
  emptyDescription: string;
  /** Concrete planned capabilities. Listed as intent, not as working features. */
  planned: readonly string[];
}

/** Honest placeholder for a feature that is not built yet. Shows no fake data. */
export function FeatureScaffold({
  title,
  summary,
  icon,
  milestone,
  emptyTitle,
  emptyDescription,
  planned,
}: FeatureScaffoldProps) {
  return (
    <div className="mx-auto w-full max-w-3xl">
      <PageHeader title={title} description={summary} />
      <EmptyState
        icon={icon}
        title={emptyTitle}
        description={emptyDescription}
        plannedFor={milestone}
      >
        <ul className="text-muted-foreground flex w-full max-w-sm flex-col gap-1.5 text-left text-sm">
          {planned.map((item) => (
            <li key={item} className="flex gap-2">
              <span aria-hidden="true" className="bg-accent mt-2 size-1 shrink-0 rounded-full" />
              {item}
            </li>
          ))}
        </ul>
      </EmptyState>
    </div>
  );
}
