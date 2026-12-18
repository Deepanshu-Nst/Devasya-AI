import type { ReactNode } from "react";

import { Badge } from "@devasya/ui/components/badge";

import { PageHeader } from "@/components/page-header";
import { ApiStatus } from "@/features/shell/api-status";

import { ThemeSetting } from "./theme-setting";

const PLANNED_SETTINGS = [
  { label: "Account and sign-in", milestone: "M2" },
  { label: "AI model and data controls", milestone: "M4" },
  { label: "Voice and microphone preferences", milestone: "M5" },
  { label: "Workspace members and sharing", milestone: "M7" },
] as const;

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

export function SettingsView() {
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4">
      <PageHeader
        title="Settings"
        description="Appearance works now. Everything else is planned."
      />
      <Section title="Appearance" description="Choose how Devasya looks. Saved in this browser.">
        <ThemeSetting />
      </Section>
      <Section title="API connection" description="Live check of the Devasya API health endpoint.">
        <ApiStatus variant="detail" />
      </Section>
      <Section title="Planned settings" description="These are not available yet.">
        <ul className="flex flex-col gap-2 text-sm">
          {PLANNED_SETTINGS.map((item) => (
            <li
              key={item.label}
              className="text-muted-foreground flex items-center justify-between gap-2"
            >
              {item.label}
              <Badge variant="accent">Planned for {item.milestone}</Badge>
            </li>
          ))}
        </ul>
      </Section>
    </div>
  );
}
