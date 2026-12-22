import { z } from "zod";

// Response shapes from docs/architecture/m2-integration-contract.md section 4.
// IDs use the lenient `guid` check (any 8-4-4-4-12 hex), timestamps stay strings.
const id = z.guid();

export const workspaceRoleSchema = z.enum(["owner", "editor", "viewer"]);
export type WorkspaceRole = z.infer<typeof workspaceRoleSchema>;

export const userProfileSchema = z.object({
  id,
  email: z.string().nullable(),
  display_name: z.string().nullable(),
  avatar_url: z.string().nullable(),
});
export type UserProfile = z.infer<typeof userProfileSchema>;

export const workspaceSummarySchema = z.object({
  id,
  name: z.string(),
  slug: z.string(),
  is_personal: z.boolean(),
  role: workspaceRoleSchema,
  created_at: z.string(),
  updated_at: z.string(),
});
export type WorkspaceSummary = z.infer<typeof workspaceSummarySchema>;

export const bootstrapSchema = z.object({
  user: userProfileSchema,
  workspaces: z.array(workspaceSummarySchema),
  default_workspace_id: id,
});
export type Bootstrap = z.infer<typeof bootstrapSchema>;

export const pageNodeSchema = z.object({
  id,
  workspace_id: id,
  parent_page_id: id.nullable(),
  title: z.string(),
  icon: z.string().nullable(),
  position: z.union([z.number(), z.string()]),
  has_children: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
});
export type PageNode = z.infer<typeof pageNodeSchema>;

export const pageAncestorSchema = z.object({
  id,
  title: z.string(),
  icon: z.string().nullable(),
});
export type PageAncestor = z.infer<typeof pageAncestorSchema>;

export const pageDetailSchema = pageNodeSchema.extend({
  created_by: id,
  archived_at: z.string().nullable(),
  ancestors: z.array(pageAncestorSchema),
  document_name: z.string(),
  can_edit: z.boolean(),
});
export type PageDetail = z.infer<typeof pageDetailSchema>;

export function paginatedSchema<T extends z.ZodType>(item: T) {
  return z.object({ items: z.array(item), next_cursor: z.string().nullable() });
}

export const pageNodePageSchema = paginatedSchema(pageNodeSchema);
export type PageNodePage = z.infer<typeof pageNodePageSchema>;

export const apiErrorEnvelopeSchema = z.object({
  error: z.object({
    code: z.string().optional(),
    message: z.string().optional(),
    request_id: z.string().nullish(),
  }),
});
