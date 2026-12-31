"use client";

import { CheckCircle2, History } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";

import { PageHeader } from "@/components/page-header";

import { useChangesetList } from "../changesets/use-changesets";
import { DECIDED_STATUSES, ReviewList } from "./review-list";

function Section({
  id,
  title,
  count,
  children,
}: {
  id: string;
  title: string;
  count?: number | undefined;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <h2 id={id} className="flex items-center gap-2 text-sm font-semibold tracking-tight">
        {title}
        {count !== undefined && count > 0 ? <Badge variant="accent">{count}</Badge> : null}
      </h2>
      {children}
    </section>
  );
}

function LoadError({ onRetry }: { onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-2 text-sm">
      <p className="text-destructive">
        Couldn&apos;t load changes. Check your connection and try again.
      </p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}

function Loading() {
  return (
    <p className="text-muted-foreground flex items-center gap-2 text-sm">
      <Spinner label="Loading changes" /> Loading…
    </p>
  );
}

export function ReviewView() {
  const pending = useChangesetList("awaiting_approval");
  const all = useChangesetList();
  const decided = (all.data?.items ?? []).filter((item) => DECIDED_STATUSES.includes(item.status));

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-8">
      <PageHeader
        title="Review"
        description="Changes Devasya and connected apps want to make. Nothing changes in your pages until you approve it."
      />
      <Section id="review-pending" title="Waiting for review" count={pending.data?.items.length}>
        {pending.isPending ? (
          <Loading />
        ) : pending.isError ? (
          <LoadError onRetry={() => void pending.refetch()} />
        ) : pending.data.items.length === 0 ? (
          <EmptyState
            icon={CheckCircle2}
            headingAs="h3"
            title="Nothing waiting for review"
            description="When Devasya proposes a change, it appears here for you to approve or reject."
            actions={
              <Button asChild variant="outline" size="sm">
                <Link href="/ask">Ask Devasya to do something</Link>
              </Button>
            }
          />
        ) : (
          <ReviewList items={pending.data.items} label="Waiting for review" />
        )}
      </Section>
      <Section id="review-decided" title="Recently decided">
        {all.isPending ? (
          <Loading />
        ) : all.isError ? (
          <LoadError onRetry={() => void all.refetch()} />
        ) : decided.length === 0 ? (
          <p className="text-muted-foreground flex items-center gap-2 text-sm">
            <History className="size-4" aria-hidden="true" />
            No decisions yet.
          </p>
        ) : (
          <ReviewList items={decided} label="Recently decided" showStatus />
        )}
      </Section>
    </div>
  );
}
