import type { Metadata } from "next";
import { connection } from "next/server";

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
    <main className="bg-background flex min-h-dvh flex-col items-center justify-center gap-6 p-6">
      <SignInCard
        nextPath={safeNextPath(first(params.next))}
        errorMessage={signInErrorMessage(first(params.error))}
        noticeMessage={signInNoticeMessage(first(params.notice))}
        configured={isSupabaseConfigured()}
      />
      <p className="text-muted-foreground text-xs">Devasya asks before it changes your pages.</p>
    </main>
  );
}
