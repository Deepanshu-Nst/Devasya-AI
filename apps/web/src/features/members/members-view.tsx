"use client";

import { UserRound } from "lucide-react";
import { useState, type ReactNode } from "react";

import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";

import { PageHeader } from "@/components/page-header";
import type { Invitation, Member } from "@/lib/api/members-schemas";

import { useWorkspaceState } from "../workspace/workspace-provider";
import { InvitePanel } from "./invite-panel";
import { InvitationsList } from "./invitations-list";
import { MemberRow } from "./member-row";
import { memberErrorMessage } from "./messages";
import { RemoveMemberDialog } from "./remove-member-dialog";
import {
  useInvitations,
  useMembers,
  useRemoveMember,
  useRevokeInvitation,
  useUpdateMemberRole,
} from "./use-members";

function Section({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <section className="bg-surface flex flex-col gap-3 rounded-lg border p-5">
      <div>
        <h2 className="font-medium">{title}</h2>
        {description ? <p className="text-muted-foreground text-sm">{description}</p> : null}
      </div>
      {children}
    </section>
  );
}

function ListSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading members" className="flex flex-col gap-3">
      {[0, 1, 2].map((i) => (
        <div key={i} className="flex items-center gap-3">
          <div className="bg-muted size-9 animate-pulse rounded-full" />
          <div className="flex flex-1 flex-col gap-1.5">
            <div className="bg-muted h-3 w-40 animate-pulse rounded" />
            <div className="bg-muted h-3 w-56 animate-pulse rounded" />
          </div>
        </div>
      ))}
    </div>
  );
}

function ErrorBlock({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-2 text-sm">
      <p className="text-destructive">{message}</p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}

export function MembersView() {
  const workspace = useWorkspaceState();
  if (workspace.status === "loading") {
    return <ListSkeleton />;
  }
  if (workspace.status === "error") {
    return <ErrorBlock message="Could not load your workspace." onRetry={workspace.retry} />;
  }
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
      <PageHeader
        title="Members"
        description={`People with access to ${workspace.workspace.name}.`}
      />
      <MembersContent isOwner={workspace.workspace.role === "owner"} />
    </div>
  );
}

function MembersContent({ isOwner }: { isOwner: boolean }) {
  const members = useMembers();
  const invitations = useInvitations(isOwner);
  const updateRole = useUpdateMemberRole();
  const remove = useRemoveMember();
  const revoke = useRevokeInvitation();
  const [feedback, setFeedback] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [removing, setRemoving] = useState<Member | null>(null);

  function changeRole(member: Member, role: "editor" | "viewer") {
    setFeedback(null);
    updateRole.mutate(
      { userId: member.user_id, role },
      {
        onSuccess: () =>
          setFeedback({ tone: "ok", text: `${member.display_name ?? "Member"} is now a ${role}.` }),
        onError: (error) => setFeedback({ tone: "error", text: memberErrorMessage(error) }),
      },
    );
  }

  function confirmRemove(member: Member) {
    setFeedback(null);
    remove.mutate(member.user_id, {
      onSuccess: () => {
        setRemoving(null);
        setFeedback({ tone: "ok", text: "Member removed." });
      },
      onError: (error) => {
        setRemoving(null);
        setFeedback({ tone: "error", text: memberErrorMessage(error) });
      },
    });
  }

  function revokeInvitation(invitation: Invitation) {
    setFeedback(null);
    revoke.mutate(invitation.id, {
      onSuccess: () => setFeedback({ tone: "ok", text: "Invitation revoked." }),
      onError: (error) => setFeedback({ tone: "error", text: memberErrorMessage(error) }),
    });
  }

  const list = members.data ?? [];
  const onlyYou = list.length === 1 && list[0]?.is_current_user === true;

  return (
    <>
      {feedback ? (
        <p
          role={feedback.tone === "error" ? "alert" : "status"}
          data-testid="members-feedback"
          className={
            feedback.tone === "error" ? "text-destructive text-sm" : "text-muted-foreground text-sm"
          }
        >
          {feedback.text}
        </p>
      ) : null}

      <Section
        title="Members"
        description={
          isOwner
            ? "Change roles or remove people. Changes apply to open editors immediately."
            : "Only owners can change roles or remove members."
        }
      >
        {members.isPending ? (
          <ListSkeleton />
        ) : members.isError ? (
          <ErrorBlock message="Could not load members." onRetry={() => void members.refetch()} />
        ) : (
          <>
            <ul className="divide-y" aria-label="Members">
              {list.map((member) => (
                <MemberRow
                  key={member.user_id}
                  member={member}
                  canManage={isOwner}
                  busy={updateRole.isPending || remove.isPending}
                  onChangeRole={changeRole}
                  onRemove={setRemoving}
                />
              ))}
            </ul>
            {onlyYou ? (
              <EmptyState
                icon={UserRound}
                title="Only you here"
                description={
                  isOwner
                    ? "Invite a teammate below to collaborate on this workspace."
                    : "You are the only member of this workspace."
                }
                className="max-w-none border-0 py-6"
              />
            ) : null}
          </>
        )}
      </Section>

      {isOwner ? (
        <>
          <Section
            title="Invite people"
            description="Create a single-use link for one e-mail address. Nothing is sent automatically."
          >
            <InvitePanel />
          </Section>
          <Section title="Pending invitations">
            {invitations.isPending ? (
              <ListSkeleton />
            ) : invitations.isError ? (
              <ErrorBlock
                message="Could not load invitations."
                onRetry={() => void invitations.refetch()}
              />
            ) : (
              <InvitationsList
                invitations={invitations.data}
                revokingId={revoke.isPending ? (revoke.variables ?? null) : null}
                onRevoke={revokeInvitation}
              />
            )}
          </Section>
        </>
      ) : null}

      <RemoveMemberDialog
        member={removing}
        pending={remove.isPending}
        onConfirm={confirmRemove}
        onClose={() => setRemoving(null)}
      />
    </>
  );
}
