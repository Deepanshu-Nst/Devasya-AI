"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, FileQuestion } from "lucide-react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useRef, useState, type RefObject } from "react";

import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";

import { env } from "@/lib/env";
import { isApiError } from "@/lib/api/errors";
import type { PageDetail } from "@/lib/api/schemas";
import { queryKeys } from "@/lib/query-keys";
import { getAccessToken } from "@/lib/supabase/access-token";

import { focusBlock } from "../editor/focus-block";
import { useSessionUser } from "../auth/session-provider";
import { useWorkspaceState } from "../workspace/workspace-provider";
import { PresenceAvatars } from "../editor/presence-avatars";
import type { EditorStatus } from "../editor/types";
import { IconPicker } from "./icon-picker";
import { PageTitle, PageTopBar, SaveIndicator, usePageTitle } from "./page-header";
import { PageMenu } from "./page-menu";
import { pageStatus } from "./page-status";
import { usePage, useSetPageIcon } from "./use-pages";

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

/**
 * One open page, keyed by id so title and sync state never cross pages: a top bar
 * (breadcrumb, the single save indicator, presence, page menu) above a centred
 * document column with the icon, the title and the editor.
 */
function PageDocument({
  page,
  editorArea,
  before,
  renderEditor,
}: {
  page: PageDetail;
  editorArea: RefObject<HTMLDivElement | null>;
  before: React.ReactNode;
  renderEditor: (onStatusChange: (status: EditorStatus) => void) => React.ReactNode;
}) {
  const title = usePageTitle(page);
  const setIcon = useSetPageIcon();
  const [editorStatus, setEditorStatus] = useState<EditorStatus | null>(null);
  const status = pageStatus({ title: title.state, canEdit: page.can_edit, editor: editorStatus });
  const focusDocument = () => {
    editorArea.current?.querySelector<HTMLElement>('[contenteditable="true"]')?.focus();
  };
  return (
    <div className="flex w-full flex-col">
      <PageTopBar page={page}>
        <SaveIndicator status={status} titleState={title.state} />
        {editorStatus && editorStatus.people.length > 0 ? (
          <PresenceAvatars users={editorStatus.people} />
        ) : null}
        {page.can_edit ? <PageMenu page={page} /> : null}
      </PageTopBar>
      <article className="mx-auto flex w-full max-w-[828px] flex-col pt-8 pb-16 sm:px-[54px] sm:pt-14">
        {before}
        <header className="group/header flex flex-col gap-1 pb-3">
          {page.can_edit ? (
            <div className={page.icon ? "-ml-1.5" : "-ml-2 flex h-7 items-center"}>
              <IconPicker
                icon={page.icon}
                onSelect={(icon) => setIcon.mutate({ pageId: page.id, icon })}
              />
            </div>
          ) : page.icon ? (
            <span aria-hidden="true" className="text-[3.25rem] leading-[4.5rem]">
              {page.icon}
            </span>
          ) : null}
          {setIcon.isError ? (
            <p role="alert" className="text-destructive text-xs">
              Could not change the icon.
            </p>
          ) : null}
          <PageTitle
            page={page}
            title={title.title}
            onChange={title.change}
            onBlur={title.flush}
            onEnter={focusDocument}
          />
        </header>
        <div ref={editorArea}>{renderEditor(setEditorStatus)}</div>
      </article>
    </div>
  );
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
    <PageDocument
      key={page.id}
      page={page}
      editorArea={editorArea}
      before={
        <>
          {conversationId ? (
            <Button asChild variant="ghost" size="sm" className="mb-4 -ml-2.5 self-start">
              <Link href={`/ask/${conversationId}`} data-testid="back-to-conversation">
                <ArrowLeft aria-hidden="true" /> Back to conversation
              </Link>
            </Button>
          ) : null}
          {blockMissing ? (
            <p role="status" className="text-muted-foreground mb-4 text-xs">
              The cited passage could not be found. The page may have changed since the answer.
            </p>
          ) : null}
        </>
      }
      renderEditor={(onStatusChange) => (
        <PageEditor
          workspaceId={page.workspace_id}
          pageId={page.id}
          documentName={page.document_name}
          canEdit={page.can_edit}
          user={{ id: user.id, name, avatarUrl: workspace.profile.avatar_url ?? user.avatarUrl }}
          collabUrl={env.NEXT_PUBLIC_COLLAB_URL}
          getAccessToken={getAccessToken}
          onAccessChange={onAccessChange}
          onStatusChange={onStatusChange}
        />
      )}
    />
  );
}
