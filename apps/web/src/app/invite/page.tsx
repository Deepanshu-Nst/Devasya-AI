import type { Metadata } from "next";
import { connection } from "next/server";

import { InviteView } from "@/features/invitations";

export const metadata: Metadata = {
  title: "Join workspace",
  // The token never appears in the URL the server sees, but keep the page out of indexes.
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default async function InvitePage() {
  await connection(); // dynamic rendering: the CSP nonce is per request
  return <InviteView />;
}
