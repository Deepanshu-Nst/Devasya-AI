import { z } from "zod";

// Response shapes from docs/architecture/m4-m5-integration-contract.md sections 5 and 6 and
// apps/api/src/devasya_api/domain/mcp.py. Secrets are only ever present in McpTokenCreated.
const id = z.guid();

export const mcpScopeSchema = z.enum(["read", "propose"]);
export type McpScope = z.infer<typeof mcpScopeSchema>;

export const mcpTokenSchema = z.object({
  id,
  workspace_id: id,
  name: z.string(),
  token_prefix: z.string(),
  scopes: z.array(z.string()),
  expires_at: z.string().nullable(),
  last_used_at: z.string().nullable(),
  revoked_at: z.string().nullable(),
  created_at: z.string(),
});
export type McpToken = z.infer<typeof mcpTokenSchema>;
export const mcpTokenListSchema = z.array(mcpTokenSchema);

export const mcpTokenCreatedSchema = z.object({ token: mcpTokenSchema, secret: z.string() });
export type McpTokenCreated = z.infer<typeof mcpTokenCreatedSchema>;

export const toolPermissionSchema = z.enum(["disabled", "read_only", "approval_required"]);
export type ToolPermission = z.infer<typeof toolPermissionSchema>;

export const mcpToolSchema = z.object({
  id,
  connection_id: id,
  name: z.string(),
  title: z.string().nullable(),
  description: z.string(),
  permission: toolPermissionSchema,
  discovered_at: z.string(),
  updated_at: z.string(),
});
export type McpTool = z.infer<typeof mcpToolSchema>;

export const connectionStatusSchema = z.enum(["untested", "connected", "error", "disabled"]);
export type ConnectionStatus = z.infer<typeof connectionStatusSchema>;

export const mcpConnectionSchema = z.object({
  id,
  workspace_id: id,
  name: z.string(),
  url: z.string(),
  transport: z.string(),
  auth_type: z.enum(["none", "bearer", "header"]),
  auth_header_name: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
  enabled: z.boolean(),
  status: connectionStatusSchema,
  last_error_code: z.string().nullable(),
  last_checked_at: z.string().nullable(),
  server_info: z.record(z.string(), z.unknown()).default({}),
  created_at: z.string(),
  updated_at: z.string(),
  tools: z.array(mcpToolSchema).default([]),
});
export type McpConnection = z.infer<typeof mcpConnectionSchema>;
export const mcpConnectionListSchema = z.array(mcpConnectionSchema);

export const mcpTestResultSchema = z.object({
  connection: mcpConnectionSchema,
  ok: z.boolean(),
  protocol_version: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
  error_code: z
    .string()
    .nullish()
    .transform((value) => value ?? null),
  discovered: z.number().default(0),
  changed_tools: z.array(z.string()).default([]),
  skipped_tools: z.number().default(0),
});
export type McpTestResult = z.infer<typeof mcpTestResultSchema>;

export const mcpInvocationSchema = z.object({
  id,
  tool_name: z.string(),
  permission: z.string(),
  status: z.string(),
  error_code: z.string().nullable(),
  duration_ms: z.number().nullable(),
  user_id: id,
  changeset_id: id.nullable(),
  created_at: z.string(),
  completed_at: z.string().nullable(),
});
export type McpInvocation = z.infer<typeof mcpInvocationSchema>;
export const mcpInvocationListSchema = z.array(mcpInvocationSchema);

/** Request body for creating a connection. Secret fields exist only in this write-only type. */
export type McpAuthInput =
  | { type: "none" }
  | { type: "bearer"; token: string }
  | { type: "header"; header_name: string; value: string };

export interface McpConnectionInput {
  name: string;
  url: string;
  auth: McpAuthInput;
  enabled?: boolean;
}
