import { api } from "./client";
import {
  invitationAcceptedSchema,
  invitationCreatedSchema,
  invitationPageSchema,
  invitationPreviewSchema,
  memberPageSchema,
  memberSchema,
  type AssignableRole,
  type Invitation,
  type InvitationAccepted,
  type InvitationCreated,
  type InvitationPreview,
  type Member,
} from "./members-schemas";

const MAX_PAGES = 20;

async function listAll<T>(
  fetchPage: (cursor: string | null) => Promise<{ items: T[]; next_cursor: string | null }>,
): Promise<T[]> {
  const items: T[] = [];
  let cursor: string | null = null;
  for (let i = 0; i < MAX_PAGES; i += 1) {
    const page: { items: T[]; next_cursor: string | null } = await fetchPage(cursor);
    items.push(...page.items);
    if (!page.next_cursor) break;
    cursor = page.next_cursor;
  }
  return items;
}

export function listMembers(workspaceId: string, signal?: AbortSignal): Promise<Member[]> {
  return listAll((cursor) =>
    api.request({
      path: `/workspaces/${workspaceId}/members`,
      query: { limit: 200, cursor },
      schema: memberPageSchema,
      signal,
    }),
  );
}

export function updateMemberRole(
  workspaceId: string,
  userId: string,
  role: AssignableRole,
): Promise<Member> {
  return api.request({
    method: "PATCH",
    path: `/workspaces/${workspaceId}/members/${userId}`,
    body: { role },
    schema: memberSchema,
  });
}

export function removeMember(workspaceId: string, userId: string): Promise<void> {
  return api.request({
    method: "DELETE",
    path: `/workspaces/${workspaceId}/members/${userId}`,
    schema: null,
  });
}

export function listInvitations(workspaceId: string, signal?: AbortSignal): Promise<Invitation[]> {
  return listAll((cursor) =>
    api.request({
      path: `/workspaces/${workspaceId}/invitations`,
      query: { limit: 200, cursor },
      schema: invitationPageSchema,
      signal,
    }),
  );
}

export function createInvitation(
  workspaceId: string,
  input: { email: string; role: AssignableRole },
): Promise<InvitationCreated> {
  return api.request({
    method: "POST",
    path: `/workspaces/${workspaceId}/invitations`,
    body: input,
    schema: invitationCreatedSchema,
  });
}

export function revokeInvitation(workspaceId: string, invitationId: string): Promise<void> {
  return api.request({
    method: "DELETE",
    path: `/workspaces/${workspaceId}/invitations/${invitationId}`,
    schema: null,
  });
}

// The token travels only in the JSON body.
export function previewInvitation(token: string, signal?: AbortSignal): Promise<InvitationPreview> {
  return api.request({
    method: "POST",
    path: "/invitations/preview",
    body: { token },
    schema: invitationPreviewSchema,
    signal,
  });
}

export function acceptInvitation(token: string): Promise<InvitationAccepted> {
  return api.request({
    method: "POST",
    path: "/invitations/accept",
    body: { token },
    schema: invitationAcceptedSchema,
  });
}
