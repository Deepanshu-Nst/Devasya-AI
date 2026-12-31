import type { Metadata } from "next";
import { connection } from "next/server";

import { Aurora } from "@devasya/ui/components/aurora";

import { signInErrorMessage, signInNoticeMessage } from "@/features/auth/messages";
import { SignInCard } from "@/features/auth/sign-in-card";
import { safeNextPath } from "@/lib/auth/safe-redirect";
import { isSupabaseConfigured } from "@/lib/supabase/config";

export const metadata: Metadata = { title: "Sign in" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export default async function SignInPage({ searchParams }: { searchParams: SearchParams }) {
  await connection(); // dynamic rendering: the CSP nonce is per request
  const params = await searchParams;
  return (
    <main className="app-canvas relative isolate flex min-h-dvh flex-col items-center justify-center gap-6 overflow-hidden p-6">
      <Aurora className="-z-10" />
      {/* A faint dot grid that fades out toward the edges. */}
      <div
        aria-hidden="true"
        className="text-foreground/10 pointer-events-none absolute inset-0 -z-10 bg-[radial-gradient(currentColor_1px,transparent_1px)] [mask-image:radial-gradient(ellipse_60%_55%_at_50%_45%,black,transparent)] bg-size-[22px_22px]"
      />
      <SignInCard
        nextPath={safeNextPath(first(params.next))}
        errorMessage={signInErrorMessage(first(params.error))}
        noticeMessage={signInNoticeMessage(first(params.notice))}
        configured={isSupabaseConfigured()}
      />
      <p className="text-subtle-foreground text-xs">Devasya asks before it changes your pages.</p>
    </main>
  );
}
