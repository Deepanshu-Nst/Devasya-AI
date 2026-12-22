"use client";

import { MessageSquarePlus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";
import { cn } from "@devasya/ui/lib/utils";

import { useConversationList, useDeleteConversation } from "./use-conversations";

export function ConversationList({
  activeId,
  onSelect,
  onDeleted,
}: {
  activeId: string | null;
  onSelect: () => void;
  onDeleted: (id: string) => void;
}) {
  const query = useConversationList();
  const remove = useDeleteConversation();
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <nav aria-label="Conversations" className="flex min-h-0 flex-1 flex-col gap-2">
      <Button asChild variant="outline" size="sm" className="justify-start">
        <Link href="/ask" onClick={onSelect} data-testid="new-conversation">
          <MessageSquarePlus aria-hidden="true" /> New conversation
        </Link>
      </Button>
      {query.isPending ? (
        <p className="text-muted-foreground flex items-center gap-2 px-1 text-xs">
          <Spinner label="Loading conversations" /> Loading…
        </p>
      ) : query.isError ? (
        <div role="alert" className="flex flex-col items-start gap-2 px-1 text-xs">
          <p className="text-destructive">Could not load conversations.</p>
          <Button size="sm" variant="outline" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : items.length === 0 ? (
        <p className="text-muted-foreground px-1 text-xs">No conversations yet.</p>
      ) : (
        <ul className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto">
          {items.map((item) => {
            const active = item.id === activeId;
            return (
              <li key={item.id} className="group relative">
                <Link
                  href={`/ask/${item.id}`}
                  onClick={onSelect}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "hover:bg-muted block truncate rounded-md px-2 py-1.5 pr-9 text-sm",
                    active && "bg-muted font-medium",
                  )}
                >
                  {item.title || "Untitled conversation"}
                </Link>
                {confirmId === item.id ? (
                  <div className="bg-popover absolute inset-0 flex items-center justify-end gap-1 rounded-md border px-1">
                    <Button
                      size="sm"
                      variant="outline"
                      className="text-destructive h-6 px-2"
                      disabled={remove.isPending}
                      onClick={() =>
                        remove.mutate(item.id, {
                          onSuccess: () => {
                            setConfirmId(null);
                            onDeleted(item.id);
                          },
                        })
                      }
                    >
                      Delete
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-6 px-2"
                      onClick={() => setConfirmId(null)}
                    >
                      Cancel
                    </Button>
                  </div>
                ) : (
                  <button
                    type="button"
                    aria-label={`Delete conversation ${item.title || "Untitled"}`}
                    onClick={() => setConfirmId(item.id)}
                    className="text-muted-foreground hover:text-destructive focus-visible:ring-ring absolute top-1/2 right-1 -translate-y-1/2 rounded p-1.5 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 focus-visible:opacity-100 focus-visible:ring-2"
                  >
                    <Trash2 className="size-3.5" aria-hidden="true" />
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {query.hasNextPage ? (
        <Button
          size="sm"
          variant="ghost"
          disabled={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          {query.isFetchingNextPage ? "Loading…" : "Load more"}
        </Button>
      ) : null}
      {remove.isError ? (
        <p role="alert" className="text-destructive px-1 text-xs">
          Could not delete the conversation.
        </p>
      ) : null}
    </nav>
  );
}
