import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ChangesetPage } from "@/features/delegate/changeset-page";

export const metadata: Metadata = { title: "Review change" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export default async function ChangesetRoute({
  params,
}: {
  params: Promise<{ changesetId: string }>;
}) {
  const { changesetId } = await params;
  if (!UUID.test(changesetId)) notFound();
  return <ChangesetPage key={changesetId} changesetId={changesetId.toLowerCase()} />;
}
