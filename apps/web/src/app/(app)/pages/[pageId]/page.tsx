import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PageView } from "@/features/pages/page-view";

export const metadata: Metadata = { title: "Page" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export default async function PageRoute({
  params,
  searchParams,
}: {
  params: Promise<{ pageId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { pageId } = await params;
  if (!UUID.test(pageId)) notFound();
  const query = await searchParams;
  // Citation links carry `workspace`, `block` (and `conversation` when opened from Ask).
  return (
    <PageView
      pageId={pageId.toLowerCase()}
      target={{
        workspace: first(query.workspace),
        block: first(query.block),
        conversation: first(query.conversation),
      }}
    />
  );
}
