"use client";

import { MoreHorizontal } from "lucide-react";

import { Avatar, AvatarFallback, AvatarImage } from "@devasya/ui/components/avatar";
import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@devasya/ui/components/dropdown-menu";

import type { AssignableRole, Member } from "@/lib/api/members-schemas";

import { initialsFor, ROLE_LABELS } from "./messages";

export function memberLabel(member: Member): string {
  return member.display_name ?? member.email ?? "Unnamed member";
}

export function MemberRow({
  member,
  canManage,
  busy,
  onChangeRole,
  onRemove,
}: {
  member: Member;
  /** Viewer is an owner. Owners and the caller themself are never editable here. */
  canManage: boolean;
  busy: boolean;
  onChangeRole: (member: Member, role: AssignableRole) => void;
  onRemove: (member: Member) => void;
}) {
  const label = memberLabel(member);
  const editable = canManage && member.role !== "owner" && !member.is_current_user;
  const otherRole: AssignableRole = member.role === "editor" ? "viewer" : "editor";

  return (
    <li
      data-testid="member-row"
      data-user-id={member.user_id}
      data-role={member.role}
      className="flex items-center gap-3 py-3"
    >
      <Avatar className="size-9">
        {member.avatar_url ? <AvatarImage src={member.avatar_url} alt="" /> : null}
        <AvatarFallback>{initialsFor(member.display_name, member.email)}</AvatarFallback>
      </Avatar>
      <div className="flex min-w-0 flex-1 flex-col">
        <span className="flex items-center gap-2 text-sm font-medium">
          <span className="truncate">{label}</span>
          {member.is_current_user ? <Badge variant="outline">You</Badge> : null}
        </span>
        {member.email && member.email !== label ? (
          <span className="text-muted-foreground truncate text-xs">{member.email}</span>
        ) : null}
      </div>
      <Badge variant={member.role === "owner" ? "accent" : "secondary"} data-testid="member-role">
        {ROLE_LABELS[member.role]}
      </Badge>
      {editable ? (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="icon" aria-label={`Actions for ${label}`} disabled={busy}>
              <MoreHorizontal />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={() => onChangeRole(member, otherRole)}>
              Make {otherRole}
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem destructive onSelect={() => onRemove(member)}>
              Remove from workspace
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : (
        // Keeps the columns aligned between managed and read-only rows.
        <span aria-hidden="true" className="size-9 shrink-0" />
      )}
    </li>
  );
}
