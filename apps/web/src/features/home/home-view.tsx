"use client";

import Link from "next/link";

import { Button } from "@devasya/ui/components/button";

import { useSessionUser } from "../auth/session-provider";
import { useChangesetList } from "../changesets/use-changesets";
import { useRunHistory } from "../delegate/use-delegate";
import { usePageChildren } from "../pages/use-pages";
import { useRecentPages } from "../pages/use-recent-pages";
import { canEditRole, useWorkspaceScope } from "../workspace/use-workspace";
import { useWorkspaceState } from "../workspace/workspace-provider";
import {
  ActivityList,
  HomeSection,
  mergeActivity,
  PendingReviewList,
  RecentPagesList,
  SectionError,
  SectionLoading,
} from "./home-sections";
import { useOnboardingDismissed } from "./onboarding";
import { OnboardingPanel } from "./onboarding-panel";
import { UniversalComposer } from "./universal-composer";

const MAX_PENDING = 5;
const MAX_RECENT = 8;

function firstName(name: string | null | undefined): string | null {
  const first = name?.trim().split(/\s+/)[0];
  return first ? first : null;
}

export function HomeView() {
  const user = useSessionUser();
  const state = useWorkspaceState();
  const scope = useWorkspaceScope();
  const canEdit = scope !== null && canEditRole(scope.role);
  const [dismissed, dismiss] = useOnboardingDismissed(user.id);

  const root = usePageChildren(null);
  const recent = useRecentPages(undefined, 20);
  const pending = useChangesetList("awaiting_approval");
  const runs = useRunHistory();

  if (state.status === "loading") {
    return (
      <div className="mx-auto w-full max-w-4xl">
        <SectionLoading label="Loading workspace" />
      </div>
    );
  }
  if (state.status === "error") {
    return (
      <div
        role="alert"
        className="mx-auto flex w-full max-w-4xl flex-col items-start gap-2 text-sm"
      >
        <p className="text-destructive">Could not load your workspace.</p>
        <Button variant="outline" size="sm" onClick={state.retry}>
          Retry
        </Button>
      </div>
    );
  }

  const name = firstName(state.profile.display_name ?? user.displayName);
  const emptyWorkspace = root.isSuccess && root.data.length === 0;
  const pendingItems = pending.data?.items ?? [];
  const activity = mergeActivity(runs.data?.pages[0]?.items ?? [], recent.data ?? []);

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-8">
      <header className="flex flex-col gap-1.5">
        <h1 className="text-2xl font-semibold tracking-tight">
          {name ? `Welcome, ${name}` : "Welcome"}
        </h1>
        <p className="text-muted-foreground text-sm">
          You&apos;re in <span className="text-foreground font-medium">{state.workspace.name}</span>
          . Talk to your workspace, Ask it questions with cited answers, or Delegate a task to an
          agent and review every change.
        </p>
      </header>

      {emptyWorkspace && !dismissed ? (
        <OnboardingPanel canEdit={canEdit} onDismiss={dismiss} />
      ) : null}

      <UniversalComposer />

      <div className="grid gap-8 lg:grid-cols-2">
        <HomeSection
          id="home-review"
          title="Needs your review"
          action={
            pendingItems.length > 0 ? (
              <Link
                href="/review"
                className="text-accent text-xs underline-offset-4 hover:underline"
              >
                Open Review
              </Link>
            ) : null
          }
        >
          {pending.isPending ? (
            <SectionLoading label="Loading changes" />
          ) : pending.isError ? (
            <SectionError what="changes" onRetry={() => void pending.refetch()} />
          ) : (
            <PendingReviewList
              items={pendingItems.slice(0, MAX_PENDING)}
              hasMore={pendingItems.length > MAX_PENDING || pending.data.next_cursor !== null}
            />
          )}
        </HomeSection>

        <HomeSection
          id="home-recent"
          title="Recent pages"
          action={
            <Link href="/pages" className="text-accent text-xs underline-offset-4 hover:underline">
              All pages
            </Link>
          }
        >
          {recent.isPending ? (
            <SectionLoading label="Loading pages" />
          ) : recent.isError ? (
            <SectionError what="recent pages" onRetry={() => void recent.refetch()} />
          ) : (
            <RecentPagesList pages={recent.data.slice(0, MAX_RECENT)} canEdit={canEdit} />
          )}
        </HomeSection>

        <div className="lg:col-span-2">
          <HomeSection id="home-activity" title="Recent activity">
            {runs.isPending || recent.isPending ? (
              <SectionLoading label="Loading activity" />
            ) : runs.isError ? (
              <SectionError what="recent activity" onRetry={() => void runs.refetch()} />
            ) : (
              <ActivityList items={activity} />
            )}
          </HomeSection>
        </div>
      </div>
    </div>
  );
}
