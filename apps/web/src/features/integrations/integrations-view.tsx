"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Button } from "@devasya/ui/components/button";

import { PageHeader } from "@/components/page-header";

import { useWorkspaceState } from "../workspace/workspace-provider";
import { ConnectionsPanel } from "./connections-panel";
import { TokenPanel } from "./token-panel";

function Section({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="bg-surface flex flex-col gap-3 rounded-lg border p-5">
      <div>
        <h2 className="font-medium">{title}</h2>
        <p className="text-muted-foreground text-sm">{description}</p>
      </div>
      {children}
    </section>
  );
}

export function IntegrationsView() {
  const workspace = useWorkspaceState();
  if (workspace.status === "loading") {
    return (
      <div aria-busy="true" aria-label="Loading" className="bg-muted h-24 animate-pulse rounded" />
    );
  }
  if (workspace.status === "error") {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">Could not load your workspace.</p>
        <Button variant="outline" size="sm" onClick={workspace.retry}>
          Retry
        </Button>
      </div>
    );
  }
  const isOwner = workspace.workspace.role === "owner";
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
      <Link
        href="/settings"
        className="text-muted-foreground hover:text-foreground flex w-fit items-center gap-1 text-sm"
      >
        <ArrowLeft className="size-4" aria-hidden="true" /> Settings
      </Link>
      <PageHeader
        title="Connected apps"
        description="Let other apps and AI tools use your workspace, and connect outside tools Devasya can use."
      />
      <Section
        title="Let other apps use your workspace"
        description={`An access token lets an app such as Claude Desktop or Cursor search and read ${workspace.workspace.name} as you. Tokens belong to you and this workspace only.`}
      >
        <TokenPanel />
      </Section>
      <Section
        title="Tools Devasya can use"
        description="Connect an outside service to give Devasya more tools. Each tool stays off until you choose how it may run."
      >
        <ConnectionsPanel canManage={isOwner} />
      </Section>
      <p className="text-muted-foreground text-xs" data-testid="integrations-technical-note">
        Technical note: connections use the Model Context Protocol (MCP) over streamable HTTP.
      </p>
    </div>
  );
}
