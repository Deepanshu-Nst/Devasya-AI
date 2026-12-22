import { isApiError } from "@/lib/api/errors";
import type { McpAuthInput, McpScope, McpToken, ToolPermission } from "@/lib/api/mcp-schemas";

/** The Devasya MCP server URL clients connect to. */
export function mcpServerUrl(apiBaseUrl: string): string {
  return `${apiBaseUrl.replace(/\/+$/, "")}/mcp`;
}

export const TOKEN_HEADER_FORMAT = "Authorization: Bearer <token>";

/** Example client configuration. The token is a placeholder, never a real value. */
export function clientConfigExample(serverUrl: string): string {
  return JSON.stringify(
    {
      mcpServers: {
        devasya: {
          url: serverUrl,
          headers: { Authorization: "Bearer <your dvs_mcp_ token>" },
        },
      },
    },
    null,
    2,
  );
}

export const SCOPE_OPTIONS: readonly {
  id: "read" | "propose";
  label: string;
  hint: string;
  scopes: McpScope[];
}[] = [
  {
    id: "read",
    label: "Read only",
    hint: "The client can search and read pages you can see.",
    scopes: ["read"],
  },
  {
    id: "propose",
    label: "Read and propose",
    hint: "The client can also propose changes. Nothing is applied until you approve it in Devasya.",
    scopes: ["read", "propose"],
  },
];

export const EXPIRY_OPTIONS: readonly { days: number; label: string }[] = [
  { days: 7, label: "7 days" },
  { days: 30, label: "30 days" },
  { days: 90, label: "90 days" },
  { days: 365, label: "1 year" },
];

export function scopeLabel(scopes: readonly string[]): string {
  return scopes.includes("propose") ? "Read and propose" : "Read only";
}

export type TokenState = "active" | "revoked" | "expired";

export function tokenState(
  token: Pick<McpToken, "revoked_at" | "expires_at">,
  now: Date = new Date(),
): TokenState {
  if (token.revoked_at) return "revoked";
  if (token.expires_at && new Date(token.expires_at).getTime() <= now.getTime()) return "expired";
  return "active";
}

export function formatDate(iso: string | null, empty = "never"): string {
  if (!iso) return empty;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return empty;
  return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export function formatDateTime(iso: string | null, empty = "never"): string {
  if (!iso) return empty;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? empty : date.toLocaleString();
}

// ----------------------------------------------------------------------- connection form
const NAME = /^[A-Za-z0-9_.-]{1,40}$/;
const HEADER = /^[A-Za-z0-9-]{1,64}$/;
const RESERVED_HEADERS = new Set([
  "host",
  "content-length",
  "content-type",
  "transfer-encoding",
  "connection",
  "upgrade",
  "te",
  "trailer",
  "accept",
  "accept-encoding",
  "cookie",
  "set-cookie",
  "origin",
  "mcp-session-id",
  "mcp-protocol-version",
  "last-event-id",
]);

export interface ConnectionFormValues {
  name: string;
  url: string;
  authType: "none" | "bearer" | "header";
  bearerToken: string;
  headerName: string;
  headerValue: string;
}

export const EMPTY_CONNECTION_FORM: ConnectionFormValues = {
  name: "",
  url: "",
  authType: "none",
  bearerToken: "",
  headerName: "",
  headerValue: "",
};

export type ConnectionFormErrors = Partial<Record<keyof ConnectionFormValues, string>>;

export function validateConnectionForm(values: ConnectionFormValues): ConnectionFormErrors {
  const errors: ConnectionFormErrors = {};
  if (!NAME.test(values.name.trim())) {
    errors.name = "Use 1 to 40 letters, numbers, dots, dashes or underscores.";
  }
  try {
    const url = new URL(values.url.trim());
    if (url.protocol !== "https:" && url.protocol !== "http:") throw new Error("scheme");
    if (url.username || url.password) errors.url = "Do not put credentials in the URL.";
  } catch {
    errors.url = "Enter a full URL such as https://mcp.example.com/mcp.";
  }
  if (values.authType === "bearer" && values.bearerToken.trim() === "") {
    errors.bearerToken = "Enter the bearer token.";
  }
  if (values.authType === "header") {
    const header = values.headerName.trim();
    if (!HEADER.test(header)) errors.headerName = "Use letters, numbers and dashes only.";
    else if (RESERVED_HEADERS.has(header.toLowerCase())) {
      errors.headerName = "This header cannot be used for authentication.";
    }
    if (values.headerValue === "") errors.headerValue = "Enter the header value.";
  }
  return errors;
}

/** Request auth from the form. The secret exists only in this return value. */
export function authFromForm(values: ConnectionFormValues): McpAuthInput {
  if (values.authType === "bearer") return { type: "bearer", token: values.bearerToken.trim() };
  if (values.authType === "header") {
    return { type: "header", header_name: values.headerName.trim(), value: values.headerValue };
  }
  return { type: "none" };
}

// ----------------------------------------------------------------------------- tool rules
export const TOOL_PERMISSION_OPTIONS: readonly {
  value: ToolPermission;
  label: string;
  explanation: string;
}[] = [
  {
    value: "disabled",
    label: "Disabled",
    explanation: "Devasya cannot see or call this tool.",
  },
  {
    value: "read_only",
    label: "Read-only",
    explanation: "Only for tools that do not change anything. Devasya may call it on its own.",
  },
  {
    value: "approval_required",
    label: "Approval required",
    explanation:
      "Devasya proposes the call and it runs once, only after you approve it. Use this for tools that can change things.",
  },
];

export const TOOL_PERMISSION_HELP =
  "New tools start disabled. If a server changes a tool's definition, it is disabled again until you re-enable it.";

export const CONNECTION_STATUS_LABELS = {
  untested: "Not tested",
  connected: "Connected",
  error: "Error",
  disabled: "Disabled",
} as const;

const ERROR_CODE_COPY: Record<string, string> = {
  ssrf_blocked: "The address is not allowed (private or local addresses are blocked).",
  connection_failed: "Could not connect to the server.",
  timeout: "The server did not answer in time.",
  unauthorized: "The server rejected the credentials.",
  protocol_error: "The service did not respond the way connected tools should.",
};

export function connectionErrorCopy(code: string | null): string {
  if (!code) return "The last check failed.";
  return ERROR_CODE_COPY[code] ?? `The last check failed (${code}).`;
}

/** Friendly copy for failed integration requests. Never includes server detail. */
export function integrationErrorMessage(error: unknown): string {
  if (isApiError(error)) {
    switch (error.code) {
      case "encryption_not_configured":
        return "Credentials cannot be stored because encryption is not configured on this server.";
      case "ssrf_blocked":
      case "url_not_allowed":
        return "That address is not allowed. Use a public https URL.";
      case "rate_limited":
        return "Too many requests. Wait a moment and try again.";
      default:
        break;
    }
    switch (error.kind) {
      case "forbidden":
        return "Only workspace owners can manage external servers.";
      case "not-found":
        return "That item no longer exists. The list was refreshed.";
      case "validation":
        return "Check the values and try again.";
      case "conflict":
        return "A connection with that name already exists.";
      case "network":
        return "Can't reach Devasya. Check your connection and try again.";
      default:
        break;
    }
  }
  return "Something went wrong. Please try again.";
}
