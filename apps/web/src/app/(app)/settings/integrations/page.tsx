import type { Metadata } from "next";

import { IntegrationsView } from "@/features/integrations";

export const metadata: Metadata = { title: "Connected apps" };

export default function IntegrationsPage() {
  return <IntegrationsView />;
}
