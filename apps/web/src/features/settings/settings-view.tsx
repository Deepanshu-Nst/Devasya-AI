"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { PageHeader } from "@/components/page-header";
import { ApiStatus } from "@/features/shell/api-status";

import { useWorkspaceScope } from "../workspace/use-workspace";
import { AccentSetting } from "./accent-setting";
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
    <section
      aria-label={title}
      className="bg-surface flex flex-col gap-4 rounded-2xl border p-5 shadow-xs sm:p-6"
    >
      <div className="flex flex-col gap-1">
        <h2 className="text-[0.9375rem] font-semibold tracking-tight">{title}</h2>
        <p className="text-muted-foreground text-sm">{description}</p>
      </div>
      {children}
    </section>
  );
}

function Subsection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2">
      <h3 className="text-sm font-medium">{title}</h3>
      {children}
    </div>
  );
}

const LINK_CLASS = "text-accent w-fit text-sm font-medium underline-offset-4 hover:underline";

export function SettingsView() {
  const scope = useWorkspaceScope();
  const isOwner = scope?.role === "owner";

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-5">
      <PageHeader
        title="Settings"
        description="Appearance, people and connected apps for this workspace."
      />
      <Section title="General" description="Choose how Devasya looks. Saved in this browser.">
        <Subsection title="Mode">
          <ThemeSetting />
        </Subsection>
        <Subsection title="Accent">
          <AccentSetting />
        </Subsection>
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
        title="Connected apps"
        description="Let other apps and AI tools use your workspace, and connect outside tools Devasya can use."
      >
        <Link href="/settings/integrations" className={LINK_CLASS}>
          Manage connected apps
        </Link>
      </Section>
      <details
        data-testid="settings-advanced"
        className="group bg-surface rounded-2xl border shadow-xs [&_summary::-webkit-details-marker]:hidden"
      >
        <summary className="focus-visible:ring-ring flex cursor-pointer list-none items-center gap-2 rounded-2xl p-5 text-[0.9375rem] font-semibold tracking-tight outline-none focus-visible:ring-2 sm:px-6">
          <ChevronRight
            aria-hidden="true"
            className="text-muted-foreground size-4 transition-transform group-open:rotate-90"
          />
          Advanced
        </summary>
        <div className="flex flex-col gap-6 px-5 pb-5 sm:px-6 sm:pb-6">
          <Subsection title="What this server can do">
            <p className="text-muted-foreground text-xs">
              Anything unavailable shows why, with a setup hint for whoever runs this server.
            </p>
            <CapabilitiesList />
          </Subsection>
          <Subsection title="Connection">
            <ApiStatus variant="detail" />
          </Subsection>
          <Subsection title="Tools">
            <ul className="flex flex-col gap-1.5" data-testid="settings-advanced-tools">
              <li>
                <Link href="/graph" className={LINK_CLASS}>
                  Knowledge graph
                </Link>
              </li>
              {isOwner ? (
                <li>
                  <Link href="/responsible-ai" className={LINK_CLASS}>
                    Open Responsible AI
                  </Link>
                </li>
              ) : null}
              <li>
                {/* The page itself checks access and says so when it is not allowed. */}
                <Link href="/evaluation" className={LINK_CLASS}>
                  Retrieval evaluation
                </Link>
              </li>
            </ul>
          </Subsection>
        </div>
      </details>
    </div>
  );
}
