"use client";

import { Archive, FolderInput, MoreHorizontal } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@devasya/ui/components/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@devasya/ui/components/dropdown-menu";

import type { PageDetail } from "@/lib/api/schemas";

import { ArchivePageDialog } from "./tree/archive-dialog";
import { describePageError } from "./tree/describe-error";
import { MovePageDialog } from "./tree/move-dialog";
import { useArchivePage, useMovePage } from "./use-pages";

/** "…" menu in the page top bar: the tree's move and archive actions for the open page. */
export function PageMenu({ page }: { page: PageDetail }) {
  const router = useRouter();
  const movePage = useMovePage();
  const archivePage = useArchivePage();
  const [moving, setMoving] = useState(false);
  const [archiving, setArchiving] = useState(false);
  const [moveError, setMoveError] = useState<string | null>(null);
  const [archiveError, setArchiveError] = useState<string | null>(null);

  return (
    <>
      {archiveError ? (
        <p role="alert" className="text-destructive text-xs">
          {archiveError}
        </p>
      ) : null}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            className="text-muted-foreground size-7"
            aria-label="Page actions"
          >
            <MoreHorizontal aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" sideOffset={6}>
          <DropdownMenuItem
            onSelect={() => {
              setMoveError(null);
              setMoving(true);
            }}
          >
            <FolderInput aria-hidden="true" /> Move to…
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            destructive
            onSelect={() => {
              setArchiveError(null);
              setArchiving(true);
            }}
          >
            <Archive aria-hidden="true" /> Archive
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <ArchivePageDialog
        node={archiving ? page : null}
        pending={archivePage.isPending}
        onConfirm={(node) =>
          archivePage.mutate(node.id, {
            onSuccess: () => {
              setArchiving(false);
              router.push("/pages");
            },
            onError: (error) => {
              setArchiving(false);
              setArchiveError(describePageError(error, "Could not archive the page."));
            },
          })
        }
        onClose={() => setArchiving(false)}
      />
      <MovePageDialog
        node={moving ? page : null}
        pending={movePage.isPending}
        error={moveError}
        onMove={(node, parentId) => {
          setMoveError(null);
          movePage.mutate(
            { pageId: node.id, parentId },
            {
              onSuccess: () => setMoving(false),
              onError: (error) =>
                setMoveError(describePageError(error, "Could not move the page.")),
            },
          );
        }}
        onClose={() => setMoving(false)}
      />
    </>
  );
}
