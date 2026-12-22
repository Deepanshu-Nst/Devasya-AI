"use client";

import { Plug, Plus } from "lucide-react";
import { useId, useState } from "react";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@devasya/ui/components/dialog";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Input } from "@devasya/ui/components/input";

import type { McpConnection, McpTestResult, McpTool, ToolPermission } from "@/lib/api/mcp-schemas";

import {
  authFromForm,
  CONNECTION_STATUS_LABELS,
  connectionErrorCopy,
  EMPTY_CONNECTION_FORM,
  formatDateTime,
  integrationErrorMessage,
  TOOL_PERMISSION_HELP,
  TOOL_PERMISSION_OPTIONS,
  validateConnectionForm,
  type ConnectionFormErrors,
  type ConnectionFormValues,
} from "./helpers";
import {
  useCreateConnection,
  useDeleteConnection,
  useMcpConnections,
  useMcpInvocations,
  useSetConnectionEnabled,
  useSetToolPermission,
  useTestConnection,
} from "./use-integrations";

function Field({
  label,
  error,
  children,
  htmlFor,
}: {
  label: string;
  error?: string | undefined;
  children: React.ReactNode;
  htmlFor: string;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={htmlFor} className="text-sm font-medium">
        {label}
      </label>
      {children}
      {error ? (
        <p id={`${htmlFor}-error`} className="text-destructive text-xs">
          {error}
        </p>
      ) : null}
    </div>
  );
}

function AddForm() {
  const create = useCreateConnection();
  const [values, setValues] = useState<ConnectionFormValues>(EMPTY_CONNECTION_FORM);
  const [errors, setErrors] = useState<ConnectionFormErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const id = useId();
  const set = <K extends keyof ConnectionFormValues>(key: K, value: ConnectionFormValues[K]) =>
    setValues((current) => ({ ...current, [key]: value }));

  return (
    <form
      aria-label="Add external MCP server"
      className="flex flex-col gap-3"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        const found = validateConnectionForm(values);
        setErrors(found);
        setAdded(null);
        setServerError(null);
        if (Object.keys(found).length > 0) return;
        create.mutate(
          { name: values.name.trim(), url: values.url.trim(), auth: authFromForm(values) },
          {
            onSuccess: (connection) => {
              // Secret inputs are wiped as soon as the request succeeded.
              setValues({ ...EMPTY_CONNECTION_FORM, authType: values.authType });
              setAdded(connection.name);
            },
            onError: (cause) => setServerError(integrationErrorMessage(cause)),
          },
        );
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name" error={errors.name} htmlFor={`${id}-name`}>
          <Input
            id={`${id}-name`}
            value={values.name}
            onChange={(event) => set("name", event.target.value)}
            aria-invalid={Boolean(errors.name)}
            aria-describedby={errors.name ? `${id}-name-error` : undefined}
            placeholder="docs-server"
            autoComplete="off"
          />
        </Field>
        <Field label="Server URL" error={errors.url} htmlFor={`${id}-url`}>
          <Input
            id={`${id}-url`}
            value={values.url}
            onChange={(event) => set("url", event.target.value)}
            aria-invalid={Boolean(errors.url)}
            aria-describedby={errors.url ? `${id}-url-error` : undefined}
            placeholder="https://mcp.example.com/mcp"
            autoComplete="off"
            inputMode="url"
          />
        </Field>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Authentication" htmlFor={`${id}-auth`}>
          <select
            id={`${id}-auth`}
            value={values.authType}
            onChange={(event) =>
              set("authType", event.target.value as ConnectionFormValues["authType"])
            }
            className="border-input bg-surface focus-visible:ring-ring h-9 rounded-md border px-2 text-sm outline-none focus-visible:ring-2"
          >
            <option value="none">None</option>
            <option value="bearer">Bearer token</option>
            <option value="header">Custom header</option>
          </select>
        </Field>
        {values.authType === "bearer" ? (
          <Field label="Bearer token" error={errors.bearerToken} htmlFor={`${id}-bearer`}>
            <Input
              id={`${id}-bearer`}
              type="password"
              value={values.bearerToken}
              onChange={(event) => set("bearerToken", event.target.value)}
              aria-invalid={Boolean(errors.bearerToken)}
              aria-describedby={`${id}-secret-note`}
              autoComplete="off"
              spellCheck={false}
            />
          </Field>
        ) : null}
      </div>
      {values.authType === "header" ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Header name" error={errors.headerName} htmlFor={`${id}-hname`}>
            <Input
              id={`${id}-hname`}
              value={values.headerName}
              onChange={(event) => set("headerName", event.target.value)}
              aria-invalid={Boolean(errors.headerName)}
              placeholder="X-Api-Key"
              autoComplete="off"
            />
          </Field>
          <Field label="Header value" error={errors.headerValue} htmlFor={`${id}-hvalue`}>
            <Input
              id={`${id}-hvalue`}
              type="password"
              value={values.headerValue}
              onChange={(event) => set("headerValue", event.target.value)}
              aria-invalid={Boolean(errors.headerValue)}
              aria-describedby={`${id}-secret-note`}
              autoComplete="off"
              spellCheck={false}
            />
          </Field>
        </div>
      ) : null}
      {values.authType !== "none" ? (
        <p id={`${id}-secret-note`} className="text-muted-foreground text-xs">
          Stored encrypted. It is never shown again, so keep your own copy. To change it later,
          disconnect and add the server again.
        </p>
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" disabled={create.isPending} data-testid="connection-add">
          <Plus aria-hidden="true" /> {create.isPending ? "Adding…" : "Add server"}
        </Button>
        {added ? (
          <p role="status" className="text-muted-foreground text-sm">
            Added “{added}”. Run “Test connection” to discover its tools.
          </p>
        ) : null}
        {serverError ? (
          <p role="alert" className="text-destructive text-sm">
            {serverError}
          </p>
        ) : null}
      </div>
    </form>
  );
}

function ToolRow({
  tool,
  canManage,
  busy,
  onChange,
}: {
  tool: McpTool;
  canManage: boolean;
  busy: boolean;
  onChange: (permission: ToolPermission) => void;
}) {
  const id = useId();
  const current = TOOL_PERMISSION_OPTIONS.find((option) => option.value === tool.permission)!;
  return (
    <li data-testid="mcp-tool" data-tool-name={tool.name} className="flex flex-col gap-1 py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-col">
          <span className="font-mono text-sm break-all">{tool.name}</span>
          {tool.description ? (
            <span className="text-muted-foreground line-clamp-2 text-xs">{tool.description}</span>
          ) : null}
        </div>
        {canManage ? (
          <div className="flex items-center gap-2">
            <label htmlFor={id} className="sr-only">
              Permission for {tool.name}
            </label>
            <select
              id={id}
              value={tool.permission}
              disabled={busy}
              aria-describedby={`${id}-help`}
              onChange={(event) => onChange(event.target.value as ToolPermission)}
              className="border-input bg-surface focus-visible:ring-ring h-8 rounded-md border px-2 text-xs outline-none focus-visible:ring-2 disabled:opacity-50"
            >
              {TOOL_PERMISSION_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
        ) : (
          <Badge variant="outline">{current.label}</Badge>
        )}
      </div>
      <p id={`${id}-help`} className="text-muted-foreground text-xs">
        {current.explanation}
      </p>
    </li>
  );
}

function Invocations({ connectionId }: { connectionId: string }) {
  const query = useMcpInvocations(connectionId, true);
  if (query.isPending) return <p className="text-muted-foreground text-sm">Loading…</p>;
  if (query.isError) {
    return (
      <p role="alert" className="text-destructive text-sm">
        {integrationErrorMessage(query.error)}
      </p>
    );
  }
  if (query.data.length === 0) {
    return <p className="text-muted-foreground text-sm">No tool calls yet.</p>;
  }
  return (
    <ul aria-label="Recent invocations" className="flex flex-col gap-1 text-sm">
      {query.data.map((call) => (
        <li key={call.id} data-testid="mcp-invocation" className="flex flex-wrap gap-x-3">
          <span className="font-mono text-xs">{call.tool_name}</span>
          <span>
            {call.status}
            {call.error_code ? ` (${call.error_code})` : ""}
          </span>
          <span className="text-muted-foreground">{call.permission}</span>
          <time className="text-muted-foreground" dateTime={call.created_at}>
            {formatDateTime(call.created_at)}
          </time>
        </li>
      ))}
    </ul>
  );
}

function ConnectionCard({
  connection,
  canManage,
  onDisconnect,
}: {
  connection: McpConnection;
  canManage: boolean;
  onDisconnect: (connection: McpConnection) => void;
}) {
  const test = useTestConnection();
  const setEnabled = useSetConnectionEnabled();
  const setPermission = useSetToolPermission();
  const [result, setResult] = useState<McpTestResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showCalls, setShowCalls] = useState(false);
  const status = connection.enabled ? connection.status : "disabled";
  const statusTone =
    status === "connected" ? "success" : status === "error" ? "destructive" : "outline";

  return (
    <li
      data-testid="mcp-connection"
      data-connection-name={connection.name}
      className="flex flex-col gap-3 rounded-lg border p-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h3 className="flex flex-wrap items-center gap-2 text-sm font-semibold">
            {connection.name}
            <Badge variant={statusTone} data-testid="connection-status">
              {CONNECTION_STATUS_LABELS[status]}
            </Badge>
          </h3>
          <span className="text-muted-foreground text-xs break-all">{connection.url}</span>
          <span className="text-muted-foreground text-xs">
            Auth:{" "}
            {connection.auth_type === "none"
              ? "none"
              : connection.auth_type === "bearer"
                ? "bearer token (hidden)"
                : `header ${connection.auth_header_name ?? ""} (value hidden)`}{" "}
            · last checked {formatDateTime(connection.last_checked_at, "never")}
          </span>
          {connection.status === "error" ? (
            <span className="text-destructive text-xs">
              {connectionErrorCopy(connection.last_error_code)}
            </span>
          ) : null}
        </div>
        {canManage ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={test.isPending}
              data-testid="connection-test"
              onClick={() => {
                setError(null);
                test.mutate(connection.id, {
                  onSuccess: setResult,
                  onError: (cause) => setError(integrationErrorMessage(cause)),
                });
              }}
            >
              {test.isPending ? "Testing…" : "Test connection"}
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={setEnabled.isPending}
              aria-pressed={connection.enabled}
              data-testid="connection-toggle"
              onClick={() => {
                setError(null);
                setEnabled.mutate(
                  { connectionId: connection.id, enabled: !connection.enabled },
                  { onError: (cause) => setError(integrationErrorMessage(cause)) },
                );
              }}
            >
              {connection.enabled ? "Disable" : "Enable"}
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => onDisconnect(connection)}
              aria-label={`Disconnect ${connection.name}`}
            >
              Disconnect
            </Button>
          </div>
        ) : null}
      </div>

      <div
        role="status"
        aria-live="polite"
        className="text-sm"
        data-testid="connection-test-result"
      >
        {result && result.connection.id === connection.id ? (
          result.ok ? (
            <p className="text-muted-foreground">
              Connected. Found {result.discovered} {result.discovered === 1 ? "tool" : "tools"}
              {result.changed_tools.length > 0
                ? `; ${result.changed_tools.length} changed and were disabled again`
                : ""}
              .
            </p>
          ) : (
            <p className="text-destructive">{connectionErrorCopy(result.error_code)}</p>
          )
        ) : null}
        {error ? <p className="text-destructive">{error}</p> : null}
      </div>

      <section aria-label={`Tools of ${connection.name}`} className="flex flex-col gap-1">
        <h4 className="text-sm font-medium">Tools</h4>
        {connection.tools.length === 0 ? (
          <p className="text-muted-foreground text-sm">
            No tools discovered yet. {canManage ? "Use “Test connection” to list them." : ""}
          </p>
        ) : (
          <>
            <p className="text-muted-foreground text-xs">{TOOL_PERMISSION_HELP}</p>
            <ul className="divide-y">
              {connection.tools.map((tool) => (
                <ToolRow
                  key={tool.id}
                  tool={tool}
                  canManage={canManage}
                  busy={setPermission.isPending}
                  onChange={(permission) => {
                    setError(null);
                    setPermission.mutate(
                      { connectionId: connection.id, toolId: tool.id, permission },
                      { onError: (cause) => setError(integrationErrorMessage(cause)) },
                    );
                  }}
                />
              ))}
            </ul>
          </>
        )}
      </section>

      <section
        aria-label={`Recent invocations of ${connection.name}`}
        className="flex flex-col gap-1"
      >
        <button
          type="button"
          aria-expanded={showCalls}
          onClick={() => setShowCalls((value) => !value)}
          className="text-accent focus-visible:ring-ring w-fit rounded text-sm font-medium outline-none hover:underline focus-visible:ring-2"
        >
          {showCalls ? "Hide recent invocations" : "Show recent invocations"}
        </button>
        {showCalls ? <Invocations connectionId={connection.id} /> : null}
      </section>
    </li>
  );
}

export function ConnectionsPanel({ canManage }: { canManage: boolean }) {
  const connections = useMcpConnections();
  const remove = useDeleteConnection();
  const [disconnecting, setDisconnecting] = useState<McpConnection | null>(null);
  const [error, setError] = useState<string | null>(null);

  return (
    <div className="flex flex-col gap-4">
      {canManage ? (
        <AddForm />
      ) : (
        <p className="text-muted-foreground text-sm" data-testid="connections-readonly">
          Only workspace owners can add, change or remove external servers. You can see what is
          connected.
        </p>
      )}
      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      ) : null}
      {connections.isPending ? (
        <div
          aria-busy="true"
          aria-label="Loading servers"
          className="bg-muted h-16 animate-pulse rounded"
        />
      ) : connections.isError ? (
        <div role="alert" className="flex flex-col items-start gap-2 text-sm">
          <p className="text-destructive">{integrationErrorMessage(connections.error)}</p>
          <Button variant="outline" size="sm" onClick={() => void connections.refetch()}>
            Retry
          </Button>
        </div>
      ) : connections.data.length === 0 ? (
        <EmptyState
          icon={Plug}
          title="No external servers"
          description={
            canManage
              ? "Add an MCP server to give the agent more tools. Tools stay disabled until you enable them."
              : "An owner can connect external MCP servers to give the agent more tools."
          }
          className="max-w-none border-0 py-6"
          headingAs="h3"
        />
      ) : (
        <ul aria-label="External MCP servers" className="flex flex-col gap-3">
          {connections.data.map((connection) => (
            <ConnectionCard
              key={connection.id}
              connection={connection}
              canManage={canManage}
              onDisconnect={setDisconnecting}
            />
          ))}
        </ul>
      )}

      <Dialog
        open={disconnecting !== null}
        onOpenChange={(open) => (open ? undefined : setDisconnecting(null))}
      >
        <DialogContent showCloseButton={false}>
          <DialogHeader>
            <DialogTitle>Disconnect this server?</DialogTitle>
            <DialogDescription>
              {disconnecting
                ? `“${disconnecting.name}” and its stored credential are deleted, and the agent loses its tools. Past invocations stay in the audit log.`
                : ""}
            </DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button
              variant="outline"
              onClick={() => setDisconnecting(null)}
              disabled={remove.isPending}
            >
              Cancel
            </Button>
            <Button
              disabled={remove.isPending || disconnecting === null}
              data-testid="connection-disconnect-confirm"
              onClick={() => {
                if (!disconnecting) return;
                setError(null);
                remove.mutate(disconnecting.id, {
                  onError: (cause) => setError(integrationErrorMessage(cause)),
                  onSettled: () => setDisconnecting(null),
                });
              }}
            >
              {remove.isPending ? "Disconnecting…" : "Disconnect"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
