"use client";

import { Button } from "@devasya/ui/components/button";
import { Badge } from "@devasya/ui/components/badge";

import type { Invitation } from "@/lib/api/members-schemas";

import { formatExpiry, ROLE_LABELS } from "./messages";

export function InvitationsList({
  invitations,
  revokingId,
  onRevoke,
}: {
  invitations: Invitation[];
  revokingId: string | null;
  onRevoke: (invitation: Invitation) => void;
}) {
  if (invitations.length === 0) {
    return <p className="text-muted-foreground text-sm">No open invitations.</p>;
  }
  return (
    <ul className="divide-y" aria-label="Open invitations">
      {invitations.map((invitation) => (
        <li
          key={invitation.id}
          data-testid="invitation-row"
          data-status={invitation.status}
          className="flex items-center gap-3 py-3"
        >
          <div className="flex min-w-0 flex-1 flex-col">
            <span className="truncate text-sm font-medium">{invitation.email}</span>
            <span className="text-muted-foreground text-xs">
              {ROLE_LABELS[invitation.role]} · {formatExpiry(invitation.expires_at)}
            </span>
          </div>
          <Badge variant={invitation.status === "pending" ? "accent" : "outline"}>
            {invitation.status === "pending" ? "Pending" : "Expired"}
          </Badge>
          <Button
            variant="outline"
            size="sm"
            aria-label={`Revoke invitation for ${invitation.email}`}
            disabled={revokingId === invitation.id}
            onClick={() => onRevoke(invitation)}
          >
            {revokingId === invitation.id ? "Revoking…" : "Revoke"}
          </Button>
        </li>
      ))}
    </ul>
  );
}
