"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, FileQuestion } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";

import { env } from "@/lib/env";
import { isApiError } from "@/lib/api/errors";
import { queryKeys } from "@/lib/query-keys";
import { getAccessToken } from "@/lib/supabase/access-token";

import { focusBlock } from "../editor/focus-block";
import { useSessionUser } from "../auth/session-provider";
import { useWorkspaceState } from "../workspace/workspace-provider";
import { PageTitleHeader } from "./page-header";
import { usePage } from "./use-pages";

// The editor is client-only (IndexedDB, WebSocket) and heavy: load it on demand, in one
// step. Importing the editor root directly (not the `@/features/editor` wrapper, which has
// its own lazy load) avoids two chained chunk requests before the editor can render.
const PageEditor = dynamic(
  () => import("@/features/editor/editor-root").then((mod) => mod.PageEditorImpl),
  {
    ssr: false,
    loading: () => (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading editor" /> Loading editor…
      </p>
    ),
  },
);

function Centered({ children }: { children: React.ReactNode }) {
  return <div className="mx-auto w-full max-w-3xl">{children}</div>;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export interface PageViewTarget {
  /** Workspace to open the page in (citation links); switched to when the user is a member. */
  workspace?: string | undefined;
  /** BlockNote block id to scroll to and highlight once the document synced. */
  block?: string | undefined;
  /** Conversation to offer "Back to conversation" for. */
  conversation?: string | undefined;
}

export function PageView({ pageId, target = {} }: { pageId: string; target?: PageViewTarget }) {
  const user = useSessionUser();
  const workspace = useWorkspaceState();
  const wantedWorkspace = target.workspace && UUID.test(target.workspace) ? target.workspace : null;
  const switchTo =
    workspace.status === "ready" &&
    wantedWorkspace &&
    wantedWorkspace !== workspace.workspace.id &&
    workspace.workspaces.some((w) => w.id === wantedWorkspace)
      ? wantedWorkspace
      : null;
  const selectWorkspace = workspace.status === "ready" ? workspace.selectWorkspace : null;
  useEffect(() => {
    if (switchTo && selectWorkspace) selectWorkspace(switchTo);
  }, [switchTo, selectWorkspace]);
  const query = usePage(pageId, switchTo === null);
  const editorArea = useRef<HTMLDivElement>(null);
  const [blockMissing, setBlockMissing] = useState(false);
  const loaded = query.isSuccess;
  const block = target.block;
  useEffect(() => {
    const root = editorArea.current;
    if (!loaded || !block || !root) return;
    return focusBlock(root, block, { onTimeout: () => setBlockMissing(true) });
  }, [loaded, block, pageId]);
  const conversationId =
    target.conversation && UUID.test(target.conversation) ? target.conversation : null;
  const queryClient = useQueryClient();
  const workspaceId = workspace.status === "ready" ? workspace.workspace.id : null;
  // The collab server is the authority. When it reports denied or read-only access, refetch
  // so canEdit, the workspace role and page availability match the server.
  const onAccessChange = () => {
    if (!workspaceId) return;
    void queryClient.invalidateQueries({
      queryKey: queryKeys.pageDetail(user.id, workspaceId, pageId),
    });
    void queryClient.invalidateQueries({ queryKey: queryKeys.bootstrap(user.id) });
  };

  if (workspace.status === "error") {
    return (
      <Centered>
        <div role="alert" className="flex flex-col items-start gap-2 text-sm">
          <p className="text-destructive">Could not load your workspace.</p>
          <Button variant="outline" size="sm" onClick={workspace.retry}>
            Retry
          </Button>
        </div>
      </Centered>
    );
  }
  if (workspace.status === "loading" || switchTo !== null || query.isPending) {
    return (
      <Centered>
        <p className="text-muted-foreground flex items-center gap-2 text-sm">
          <Spinner label="Loading page" /> Loading page…
        </p>
      </Centered>
    );
  }
  if (query.isError) {
    // Non-members and missing/archived pages are indistinguishable by design (404).
    if (isApiError(query.error, "not-found")) {
      return (
        <EmptyState
          icon={FileQuestion}
          headingAs="h1"
          title="Page not found"
          description="This page does not exist, was archived, or you do not have access to it."
          actions={
            <Button asChild variant="outline">
              <Link href="/pages">Back to pages</Link>
            </Button>
          }
        />
      );
    }
    return (
      <Centered>
        <div role="alert" className="flex flex-col items-start gap-2 text-sm">
          <p className="text-destructive">Could not load this page.</p>
          <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      </Centered>
    );
  }

  const page = query.data;
  const name = workspace.profile.display_name ?? user.displayName ?? user.email ?? "Unknown user";
  return (
    <Centered>
      {conversationId ? (
        <Button asChild variant="ghost" size="sm" className="mb-2 -ml-2">
          <Link href={`/ask/${conversationId}`} data-testid="back-to-conversation">
            <ArrowLeft aria-hidden="true" /> Back to conversation
          </Link>
        </Button>
      ) : null}
      {blockMissing ? (
        <p role="status" className="text-muted-foreground mb-2 text-xs">
          The cited passage could not be found. The page may have changed since the answer.
        </p>
      ) : null}
      <PageTitleHeader key={page.id} page={page} />
      <div ref={editorArea}>
        <PageEditor
          key={page.id}
          workspaceId={page.workspace_id}
          pageId={page.id}
          documentName={page.document_name}
          canEdit={page.can_edit}
          user={{ id: user.id, name, avatarUrl: workspace.profile.avatar_url ?? user.avatarUrl }}
          collabUrl={env.NEXT_PUBLIC_COLLAB_URL}
          getAccessToken={getAccessToken}
          onAccessChange={onAccessChange}
        />
      </div>
    </Centered>
  );
}
