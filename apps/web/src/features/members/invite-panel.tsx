"use client";

import { Check, Copy } from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";

import { Button } from "@devasya/ui/components/button";
import { Input } from "@devasya/ui/components/input";

import type { AssignableRole } from "@/lib/api/members-schemas";

import { memberErrorMessage } from "./messages";
import { useCreateInvitation } from "./use-members";

/** The link is kept in component state only: never in the query cache, URL or storage. */
export function InvitePanel() {
  const emailId = useId();
  const roleId = useId();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<AssignableRole>("editor");
  const [link, setLink] = useState<{ email: string; url: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const linkInput = useRef<HTMLInputElement>(null);
  const create = useCreateInvitation();

  function submit(event: FormEvent) {
    event.preventDefault();
    const target = email.trim();
    if (!target) return;
    setCopied(false);
    create.mutate(
      { email: target, role },
      {
        onSuccess: (created) => {
          setLink({ email: created.invitation.email, url: created.invite_url });
          setEmail("");
        },
      },
    );
  }

  async function copy() {
    if (!link) return;
    try {
      await navigator.clipboard.writeText(link.url);
      setCopied(true);
    } catch {
      // Clipboard may be blocked: select the text so the user can copy it manually.
      linkInput.current?.select();
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
        <div className="flex min-w-56 flex-1 flex-col gap-1.5">
          <label htmlFor={emailId} className="text-sm font-medium">
            E-mail address
          </label>
          <Input
            id={emailId}
            type="email"
            required
            autoComplete="off"
            placeholder="teammate@example.com"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor={roleId} className="text-sm font-medium">
            Role
          </label>
          <select
            id={roleId}
            value={role}
            onChange={(event) => setRole(event.target.value as AssignableRole)}
            className="border-input bg-surface h-9 rounded-md border px-3 text-sm"
          >
            <option value="editor">Editor (can edit)</option>
            <option value="viewer">Viewer (read only)</option>
          </select>
        </div>
        <Button type="submit" disabled={create.isPending || email.trim() === ""}>
          {create.isPending ? "Creating…" : "Create invite link"}
        </Button>
      </form>
      {create.isError ? (
        <p role="alert" className="text-destructive text-sm">
          {memberErrorMessage(create.error)}
        </p>
      ) : null}
      {link ? (
        <div
          data-testid="invite-link-panel"
          className="bg-muted flex flex-col gap-2 rounded-md border p-3"
        >
          <p className="text-sm">
            Invite link for <strong>{link.email}</strong>. Only that e-mail address can accept it.
          </p>
          <div className="flex gap-2">
            <Input
              ref={linkInput}
              readOnly
              aria-label="Invite link"
              data-testid="invite-link"
              value={link.url}
              onFocus={(event) => event.currentTarget.select()}
            />
            <Button variant="outline" onClick={() => void copy()}>
              {copied ? <Check /> : <Copy />}
              {copied ? "Copied" : "Copy"}
            </Button>
            <Button variant="ghost" onClick={() => setLink(null)}>
              Done
            </Button>
          </div>
          <p className="text-muted-foreground text-xs">
            This link is shown once. Copy it now and send it yourself; it can&apos;t be shown again.
            Revoke the invitation below if it was shared by mistake.
          </p>
        </div>
      ) : null}
    </div>
  );
}
