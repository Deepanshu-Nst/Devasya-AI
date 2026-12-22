"use client";

import { Check, Copy, KeyRound, TriangleAlert } from "lucide-react";
import { useId, useRef, useState } from "react";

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

import { env } from "@/lib/env";
import type { McpToken } from "@/lib/api/mcp-schemas";

import {
  clientConfigExample,
  EXPIRY_OPTIONS,
  formatDate,
  integrationErrorMessage,
  mcpServerUrl,
  SCOPE_OPTIONS,
  scopeLabel,
  tokenState,
  TOKEN_HEADER_FORMAT,
} from "./helpers";
import { useCreateMcpToken, useMcpTokens, useRevokeMcpToken } from "./use-integrations";

function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <>
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={() => {
          navigator.clipboard
            .writeText(value)
            .then(() => {
              setFailed(false);
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            })
            .catch(() => setFailed(true));
        }}
      >
        {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
        {copied ? "Copied" : label}
      </Button>
      <span role="status" className="sr-only">
        {copied
          ? "Copied to the clipboard"
          : failed
            ? "Copy failed. Select the text and copy it."
            : ""}
      </span>
      {failed ? (
        <span className="text-destructive text-xs">Copy failed. Select the text and copy it.</span>
      ) : null}
    </>
  );
}

function Instructions() {
  const url = mcpServerUrl(env.NEXT_PUBLIC_API_BASE_URL);
  return (
    <div className="bg-surface-muted flex flex-col gap-2 rounded-md border p-3 text-sm">
      <p className="font-medium">Connect an MCP client</p>
      <dl className="grid gap-x-3 gap-y-1 sm:grid-cols-[auto_1fr]">
        <dt className="text-muted-foreground">Server URL</dt>
        <dd className="flex flex-wrap items-center gap-2">
          <code
            data-testid="mcp-server-url"
            className="bg-muted rounded px-1.5 py-0.5 text-xs break-all"
          >
            {url}
          </code>
          <CopyButton value={url} label="Copy URL" />
        </dd>
        <dt className="text-muted-foreground">Transport</dt>
        <dd>Streamable HTTP</dd>
        <dt className="text-muted-foreground">Header</dt>
        <dd>
          <code className="bg-muted rounded px-1.5 py-0.5 text-xs">{TOKEN_HEADER_FORMAT}</code>
        </dd>
      </dl>
      <details>
        <summary className="text-accent focus-visible:ring-ring w-fit cursor-pointer rounded text-xs outline-none focus-visible:ring-2">
          Example client configuration
        </summary>
        <pre className="bg-muted mt-2 overflow-x-auto rounded-md p-2 text-xs">
          {clientConfigExample(url)}
        </pre>
      </details>
    </div>
  );
}

function CreateForm({ onCreated }: { onCreated: (secret: string, name: string) => void }) {
  const create = useCreateMcpToken();
  const [name, setName] = useState("");
  const [scope, setScope] = useState<"read" | "propose">("read");
  const [days, setDays] = useState(90);
  const [error, setError] = useState<string | null>(null);
  const nameId = useId();
  const expiryId = useId();

  return (
    <form
      aria-label="Create access token"
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (!name.trim()) return;
        setError(null);
        const scopes = SCOPE_OPTIONS.find((option) => option.id === scope)!.scopes;
        create.mutate(
          { name: name.trim(), scopes, expiresInDays: days },
          {
            onSuccess: (created) => {
              onCreated(created.secret, created.token.name);
              setName("");
              // The mutation cache keeps `data`; drop it so the secret lives only in the dialog.
              create.reset();
            },
            onError: (cause) => setError(integrationErrorMessage(cause)),
          },
        );
      }}
    >
      <div className="grid gap-3 sm:grid-cols-[1fr_auto_auto]">
        <div className="flex flex-col gap-1">
          <label htmlFor={nameId} className="text-sm font-medium">
            Token name
          </label>
          <Input
            id={nameId}
            value={name}
            onChange={(event) => setName(event.target.value)}
            maxLength={100}
            placeholder="Claude Desktop on my laptop"
            required
          />
        </div>
        <fieldset className="flex flex-col gap-1">
          <legend className="text-sm font-medium">Access</legend>
          <div className="flex flex-col gap-1">
            {SCOPE_OPTIONS.map((option) => (
              <label key={option.id} className="flex items-start gap-2 text-sm">
                <input
                  type="radio"
                  name="mcp-scope"
                  value={option.id}
                  checked={scope === option.id}
                  onChange={() => setScope(option.id)}
                  className="mt-1"
                />
                <span>
                  {option.label}
                  <span className="text-muted-foreground block text-xs">{option.hint}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="flex flex-col gap-1">
          <label htmlFor={expiryId} className="text-sm font-medium">
            Expires after
          </label>
          <select
            id={expiryId}
            value={days}
            onChange={(event) => setDays(Number(event.target.value))}
            className="border-input bg-surface focus-visible:ring-ring h-9 rounded-md border px-2 text-sm outline-none focus-visible:ring-2"
          >
            {EXPIRY_OPTIONS.map((option) => (
              <option key={option.days} value={option.days}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="flex items-center gap-3">
        <Button
          type="submit"
          disabled={create.isPending || !name.trim()}
          data-testid="token-create"
        >
          <KeyRound aria-hidden="true" /> {create.isPending ? "Creating…" : "Create token"}
        </Button>
        {error ? (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        ) : null}
      </div>
    </form>
  );
}

function SecretDialog({
  secret,
  name,
  onClose,
}: {
  secret: string | null;
  name: string;
  onClose: () => void;
}) {
  return (
    <Dialog open={secret !== null} onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent showCloseButton={false} data-testid="token-secret-dialog">
        <DialogHeader>
          <DialogTitle>Copy your token now</DialogTitle>
          <DialogDescription>
            This is the only time the token “{name}” is shown. Devasya stores only a hash, so it
            cannot be shown again. If you lose it, revoke it and create a new one.
          </DialogDescription>
        </DialogHeader>
        <p className="text-destructive flex items-start gap-2 text-sm">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          Treat it like a password. Anyone with it can use your access to this workspace.
        </p>
        <code
          data-testid="token-secret"
          className="bg-muted rounded-md p-2 text-xs break-all select-all"
        >
          {secret}
        </code>
        <div className="flex flex-wrap items-center justify-end gap-2">
          {secret ? <CopyButton value={secret} label="Copy token" /> : null}
          <Button onClick={onClose} data-testid="token-secret-done">
            I have saved it
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function TokenRow({
  token,
  onRevoke,
  busy,
}: {
  token: McpToken;
  onRevoke: (token: McpToken) => void;
  busy: boolean;
}) {
  const state = tokenState(token);
  return (
    <li
      data-testid="token-row"
      data-token-name={token.name}
      data-token-state={state}
      className="flex flex-wrap items-center justify-between gap-2 py-3"
    >
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="flex flex-wrap items-center gap-2 text-sm font-medium">
          {token.name}
          <Badge variant={state === "active" ? "success" : "outline"}>
            {state === "active" ? "Active" : state === "revoked" ? "Revoked" : "Expired"}
          </Badge>
          <Badge variant="outline">{scopeLabel(token.scopes)}</Badge>
        </span>
        <span className="text-muted-foreground text-xs">
          <code>{token.token_prefix}…</code> · created {formatDate(token.created_at)} ·{" "}
          {token.expires_at ? `expires ${formatDate(token.expires_at)}` : "no expiry"} · last used{" "}
          {formatDate(token.last_used_at)}
        </span>
      </div>
      {state === "active" ? (
        <Button
          variant="outline"
          size="sm"
          disabled={busy}
          onClick={() => onRevoke(token)}
          aria-label={`Revoke ${token.name}`}
        >
          Revoke
        </Button>
      ) : null}
    </li>
  );
}

export function TokenPanel() {
  const tokens = useMcpTokens();
  const revoke = useRevokeMcpToken();
  const [created, setCreated] = useState<{ secret: string; name: string } | null>(null);
  const [revoking, setRevoking] = useState<McpToken | null>(null);
  const [error, setError] = useState<string | null>(null);
  const revokeTrigger = useRef<HTMLElement | null>(null);

  const list = tokens.data ?? [];
  return (
    <div className="flex flex-col gap-4">
      <Instructions />
      <CreateForm onCreated={(secret, name) => setCreated({ secret, name })} />
      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      ) : null}
      {tokens.isPending ? (
        <div
          aria-busy="true"
          aria-label="Loading tokens"
          className="bg-muted h-12 animate-pulse rounded"
        />
      ) : tokens.isError ? (
        <div role="alert" className="flex flex-col items-start gap-2 text-sm">
          <p className="text-destructive">{integrationErrorMessage(tokens.error)}</p>
          <Button variant="outline" size="sm" onClick={() => void tokens.refetch()}>
            Retry
          </Button>
        </div>
      ) : list.length === 0 ? (
        <EmptyState
          icon={KeyRound}
          title="No access tokens yet"
          description="Create a token to let an MCP client such as Claude Desktop or Cursor search your workspace."
          className="max-w-none border-0 py-6"
          headingAs="h3"
        />
      ) : (
        <ul aria-label="Access tokens" className="divide-y">
          {list.map((token) => (
            <TokenRow
              key={token.id}
              token={token}
              busy={revoke.isPending}
              onRevoke={(t) => {
                revokeTrigger.current = document.activeElement as HTMLElement | null;
                setRevoking(t);
              }}
            />
          ))}
        </ul>
      )}

      <SecretDialog
        secret={created?.secret ?? null}
        name={created?.name ?? ""}
        onClose={() => setCreated(null)}
      />

      <Dialog
        open={revoking !== null}
        onOpenChange={(open) => (open ? undefined : setRevoking(null))}
      >
        <DialogContent
          showCloseButton={false}
          onCloseAutoFocus={(event) => {
            if (revokeTrigger.current?.isConnected) {
              event.preventDefault();
              revokeTrigger.current.focus();
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>Revoke this token?</DialogTitle>
            <DialogDescription>
              {revoking
                ? `Clients using “${revoking.name}” stop working immediately. This cannot be undone.`
                : ""}
            </DialogDescription>
          </DialogHeader>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setRevoking(null)} disabled={revoke.isPending}>
              Cancel
            </Button>
            <Button
              disabled={revoke.isPending || revoking === null}
              data-testid="token-revoke-confirm"
              onClick={() => {
                if (!revoking) return;
                setError(null);
                revoke.mutate(revoking.id, {
                  onError: (cause) => setError(integrationErrorMessage(cause)),
                  onSettled: () => setRevoking(null),
                });
              }}
            >
              {revoke.isPending ? "Revoking…" : "Revoke token"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
