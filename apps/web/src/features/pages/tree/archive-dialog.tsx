"use client";

import { Button } from "@devasya/ui/components/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@devasya/ui/components/dialog";

import type { PageNode } from "@/lib/api/schemas";

import { displayTitle } from "./tree-context";

export function ArchivePageDialog({
  node,
  pending,
  onConfirm,
  onClose,
}: {
  node: PageNode | null;
  pending: boolean;
  onConfirm: (node: PageNode) => void;
  onClose: () => void;
}) {
  return (
    <Dialog open={node !== null} onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>Archive page?</DialogTitle>
          <DialogDescription>
            {node ? `“${displayTitle(node.title)}” and every page inside it will be archived.` : ""}
          </DialogDescription>
        </DialogHeader>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button
            variant="default"
            disabled={pending || node === null}
            onClick={() => node && onConfirm(node)}
          >
            {pending ? "Archiving…" : "Archive"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
