import type { Metadata } from "next";

import { TalkWorkspace } from "@/features/talk/talk-workspace";

export const metadata: Metadata = { title: "Talk" };

export default function TalkPage() {
  return <TalkWorkspace />;
}
