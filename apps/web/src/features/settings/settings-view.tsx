"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { PageHeader } from "@/components/page-header";
import { ApiStatus } from "@/features/shell/api-status";

import { useWorkspaceScope } from "../workspace/use-workspace";
import { CapabilitiesList } from "./capabilities-section";
import { ThemeSetting } from "./theme-setting";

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
    <section className="bg-surface flex flex-col gap-3 rounded-lg border p-5">
      <div>
        <h2 className="font-medium">{title}</h2>
        <p className="text-muted-foreground text-sm">{description}</p>
      </div>
      {children}
    </section>
  );
}

const LINK_CLASS = "text-accent w-fit text-sm font-medium underline-offset-4 hover:underline";

export function SettingsView() {
  const scope = useWorkspaceScope();
  const isOwner = scope?.role === "owner";

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
      <PageHeader
        title="Settings"
        description="Appearance, people, connected tools and what this server can do."
      />
      <Section title="Appearance" description="Choose how Devasya looks. Saved in this browser.">
        <ThemeSetting />
      </Section>
      <Section
        title="Members and sharing"
        description="See who has access to this workspace, change roles and invite people."
      >
        <Link href="/settings/members" className={LINK_CLASS}>
          Manage members
        </Link>
      </Section>
      <Section
        title="Integrations"
        description="MCP access tokens for other tools, and external MCP servers for the agent."
      >
        <Link href="/settings/integrations" className={LINK_CLASS}>
          Manage integrations
        </Link>
      </Section>
      {isOwner ? (
        <Section
          title="Responsible AI"
          description="Safety signals, model versions and evaluation results for this workspace."
        >
          <Link href="/responsible-ai" className={LINK_CLASS}>
            Open Responsible AI
          </Link>
        </Section>
      ) : null}
      <Section
        title="Capabilities"
        description="What this Devasya server can do right now. Anything unavailable shows the reason, so an administrator can fix the setup."
      >
        <CapabilitiesList />
      </Section>
      <Section title="API connection" description="Live check of the Devasya API health endpoint.">
        <ApiStatus variant="detail" />
      </Section>
    </div>
  );
}
