"use client";

import { Button } from "@devasya/ui/components/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@devasya/ui/components/dialog";

import type { Member } from "@/lib/api/members-schemas";

import { memberLabel } from "./member-row";

export function RemoveMemberDialog({
  member,
  pending,
  onConfirm,
  onClose,
}: {
  member: Member | null;
  pending: boolean;
  onConfirm: (member: Member) => void;
  onClose: () => void;
}) {
  return (
    <Dialog open={member !== null} onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>Remove member?</DialogTitle>
          <DialogDescription>
            {member
              ? `${memberLabel(member)} will lose access to this workspace and its pages immediately. Their open editors are disconnected.`
              : ""}
          </DialogDescription>
        </DialogHeader>
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={onClose} disabled={pending}>
            Cancel
          </Button>
          <Button disabled={pending || member === null} onClick={() => member && onConfirm(member)}>
            {pending ? "Removing…" : "Remove"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
