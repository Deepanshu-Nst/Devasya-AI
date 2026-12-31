import { z } from "zod";

import { paginatedSchema, workspaceRoleSchema, workspaceSummarySchema } from "./schemas";

// Response shapes from docs/architecture/m3-integration-contract.md section 3.
const id = z.guid();

export const assignableRoleSchema = z.enum(["editor", "viewer"]);
export type AssignableRole = z.infer<typeof assignableRoleSchema>;

export const invitationStatusSchema = z.enum(["pending", "expired", "accepted", "revoked"]);
export type InvitationStatus = z.infer<typeof invitationStatusSchema>;

export const memberSchema = z.object({
  user_id: id,
  display_name: z.string().nullable(),
  avatar_url: z.string().nullable(),
  /** Non-null only when the caller is an owner of the workspace. */
  email: z.string().nullable(),
  role: workspaceRoleSchema,
  joined_at: z.string(),
  is_current_user: z.boolean(),
});
export type Member = z.infer<typeof memberSchema>;
export const memberPageSchema = paginatedSchema(memberSchema);

export const invitationSchema = z.object({
  id,
  email: z.string(),
  role: assignableRoleSchema,
  status: invitationStatusSchema,
  invited_by: id,
  created_at: z.string(),
  expires_at: z.string(),
});
export type Invitation = z.infer<typeof invitationSchema>;
export const invitationPageSchema = paginatedSchema(invitationSchema);

export const invitationCreatedSchema = z.object({
  invitation: invitationSchema,
  /** Contains the one-time token in its fragment. Never log or persist it. */
  invite_url: z.string(),
});
export type InvitationCreated = z.infer<typeof invitationCreatedSchema>;

export const invitationPreviewSchema = z.object({
  workspace_id: id,
  workspace_name: z.string(),
  role: assignableRoleSchema,
  expires_at: z.string(),
  status: invitationStatusSchema,
});
export type InvitationPreview = z.infer<typeof invitationPreviewSchema>;

export const invitationAcceptedSchema = z.object({
  status: z.enum(["accepted", "already_member"]),
  workspace: workspaceSummarySchema,
});
export type InvitationAccepted = z.infer<typeof invitationAcceptedSchema>;
