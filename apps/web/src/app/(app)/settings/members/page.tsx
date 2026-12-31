import type { Metadata } from "next";

import { MembersView } from "@/features/members";

export const metadata: Metadata = { title: "Members" };

export default function MembersPage() {
  return <MembersView />;
}
