"use client";

import { MessageSquarePlus, MessagesSquare, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useId, useState } from "react";

import { Button } from "@devasya/ui/components/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@devasya/ui/components/dialog";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Input } from "@devasya/ui/components/input";
import { Spinner } from "@devasya/ui/components/spinner";

import { PageHeader } from "@/components/page-header";
import type { ConversationSummary } from "@/lib/api/ask-schemas";
import { absoluteTime, relativeTime } from "@/lib/relative-time";

import { useConversationList, useDeleteConversation } from "../ask/use-conversations";

export function conversationTitle(item: Pick<ConversationSummary, "title">): string {
  return item.title.trim() || "Untitled conversation";
}

/** Case-insensitive match of every word of `filter` against the title. */
export function filterConversations<T extends Pick<ConversationSummary, "title">>(
  items: readonly T[],
  filter: string,
): T[] {
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return [...items];
  return items.filter((item) => {
    const title = conversationTitle(item).toLowerCase();
    return words.every((word) => title.includes(word));
  });
}

export function ConversationsView() {
  const query = useConversationList();
  const remove = useDeleteConversation();
  const [filter, setFilter] = useState("");
  const [target, setTarget] = useState<ConversationSummary | null>(null);
  const filterId = useId();

  const items = query.data?.pages.flatMap((page) => page.items) ?? [];
  const visible = filterConversations(items, filter);

  function confirmDelete() {
    if (!target) return;
    remove.mutate(target.id, { onSuccess: () => setTarget(null) });
  }

  let body;
  if (query.isPending) {
    body = (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading conversations" /> Loading conversations…
      </p>
    );
  } else if (query.isError) {
    body = (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">
          Couldn&apos;t load your conversations. Check your connection and try again.
        </p>
        <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
          Retry
        </Button>
      </div>
    );
  } else if (items.length === 0) {
    body = (
      <EmptyState
        icon={MessagesSquare}
        title="No conversations yet"
        description="Ask Devasya anything to start one."
        data-testid="conversations-empty"
        actions={
          <Button asChild>
            <Link href="/ask">
              <MessageSquarePlus aria-hidden="true" />
              Start one
            </Link>
          </Button>
        }
      />
    );
  } else {
    body = (
      <div className="flex flex-col gap-4">
        <div className="relative">
          <label htmlFor={filterId} className="sr-only">
            Filter conversations
          </label>
          <Search
            className="text-muted-foreground pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2"
            aria-hidden="true"
          />
          <Input
            id={filterId}
            type="search"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            placeholder="Filter by title"
            className="pl-9"
            data-testid="conversations-filter"
          />
        </div>
        {visible.length === 0 ? (
          <p className="text-muted-foreground text-sm" data-testid="conversations-no-match">
            No conversations match “{filter.trim()}”.
            {query.hasNextPage ? " Load more to search older ones." : null}
          </p>
        ) : (
          <ul
            aria-label="Conversations"
            data-testid="conversations-list"
            className="bg-surface flex flex-col divide-y overflow-hidden rounded-xl border shadow-xs"
          >
            {visible.map((item) => (
              <li
                key={item.id}
                data-testid="conversation-row"
                className="group hover:bg-surface-muted flex items-center gap-2 pr-2 transition-colors"
              >
                <Link
                  href={`/ask/${item.id}`}
                  className="focus-visible:ring-ring flex min-w-0 flex-1 items-center gap-3 px-4 py-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-inset"
                >
                  <span className="flex-1 truncate font-medium">{conversationTitle(item)}</span>
                  <time
                    dateTime={item.updated_at}
                    title={absoluteTime(item.updated_at)}
                    className="text-muted-foreground shrink-0 text-xs"
                  >
                    {relativeTime(item.updated_at)}
                  </time>
                </Link>
                <Button
                  variant="ghost"
                  size="icon"
                  className="text-muted-foreground hover:text-destructive size-8 focus-visible:opacity-100 sm:opacity-0 sm:group-focus-within:opacity-100 sm:group-hover:opacity-100"
                  aria-label={`Delete conversation ${conversationTitle(item)}`}
                  data-testid="conversation-delete"
                  onClick={() => {
                    remove.reset();
                    setTarget(item);
                  }}
                >
                  <Trash2 aria-hidden="true" />
                </Button>
              </li>
            ))}
          </ul>
        )}
        {query.hasNextPage ? (
          <Button
            variant="ghost"
            size="sm"
            className="self-center"
            disabled={query.isFetchingNextPage}
            onClick={() => void query.fetchNextPage()}
            data-testid="conversations-load-more"
          >
            {query.isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        ) : null}
      </div>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      <PageHeader title="Conversations" description="Everything you've asked and delegated.">
        {items.length > 0 ? (
          <Button asChild variant="outline" size="sm">
            <Link href="/ask">
              <MessageSquarePlus aria-hidden="true" />
              New conversation
            </Link>
          </Button>
        ) : null}
      </PageHeader>
      {body}
      <Dialog
        open={target !== null}
        onOpenChange={(open) => (open || remove.isPending ? undefined : setTarget(null))}
      >
        <DialogContent showCloseButton={false} data-testid="conversation-delete-dialog">
          <DialogHeader>
            <DialogTitle>Delete conversation?</DialogTitle>
            <DialogDescription>
              {target
                ? `“${conversationTitle(target)}” and its messages will be deleted. Pages and changes made from it stay.`
                : ""}
            </DialogDescription>
          </DialogHeader>
          {remove.isError ? (
            <p role="alert" className="text-destructive text-sm">
              Couldn&apos;t delete the conversation. Try again.
            </p>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setTarget(null)} disabled={remove.isPending}>
              Cancel
            </Button>
            <Button
              variant="outline"
              className="text-destructive"
              onClick={confirmDelete}
              disabled={remove.isPending}
              data-testid="conversation-delete-confirm"
            >
              {remove.isPending ? "Deleting…" : "Delete"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
