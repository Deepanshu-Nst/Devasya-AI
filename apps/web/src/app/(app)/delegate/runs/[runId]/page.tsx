import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { RunDetail } from "@/features/delegate/run-detail";

export const metadata: Metadata = { title: "Delegate run" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function RunPage({ params }: { params: Promise<{ runId: string }> }) {
  const { runId } = await params;
  if (!UUID.test(runId)) notFound();
  return <RunDetail key={runId} runId={runId.toLowerCase()} />;
}
