"use client";

import { useQueryClient } from "@tanstack/react-query";
import { MailCheck, MailX } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import { acceptInvitation, previewInvitation } from "@/lib/api/members";
import type { InvitationPreview } from "@/lib/api/members-schemas";
import { signInUrlPath } from "@/lib/auth/route-access";
import { getBrowserSupabase } from "@/lib/supabase/client";
import { queryKeys } from "@/lib/query-keys";

import { writeSelectedWorkspaceId } from "../workspace/selected-workspace";
import { problemForError, problemForStatus, type InviteProblem } from "./messages";
import { clearStashedToken, readStashedToken, stashToken, tokenFromHash } from "./token-stash";

type State =
  | { phase: "checking" }
  | { phase: "problem"; problem: InviteProblem }
  | { phase: "preview"; preview: InvitationPreview; userId: string; accepting: boolean }
  | { phase: "joined" };

const ROLE_COPY = {
  editor: "Editor: you can read and edit pages.",
  viewer: "Viewer: you can read pages but not edit them.",
} as const;

function Card({ children }: { children: React.ReactNode }) {
  return (
    <main className="flex min-h-dvh items-center justify-center p-6">
      <div className="bg-surface flex w-full max-w-md flex-col gap-4 rounded-xl border p-8 shadow-sm">
        {children}
      </div>
    </main>
  );
}

const NO_TOKEN: InviteProblem = {
  title: "No invitation found",
  description: "Open the full invitation link you were sent, including the part after the #.",
  keepToken: false,
};

/**
 * Signed-in invitation page. The token comes from the URL fragment, is moved to
 * sessionStorage, removed from the address bar, and only ever sent in a JSON body.
 */
export function InviteView() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [state, setState] = useState<State>({ phase: "checking" });
  const token = useRef<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    async function run() {
      const fromHash = tokenFromHash(window.location.hash);
      if (fromHash) {
        stashToken(fromHash, window.sessionStorage);
        // Drop the fragment from the address bar and history entry.
        window.history.replaceState(null, "", window.location.pathname);
      }
      const value = fromHash ?? readStashedToken(window.sessionStorage);
      token.current = value;
      if (!value) {
        setState({ phase: "problem", problem: NO_TOKEN });
        return;
      }
      const { data } = await getBrowserSupabase().auth.getSession();
      if (controller.signal.aborted) return;
      const userId = data.session?.user.id;
      if (!userId) {
        // The token stays stashed; sign-in returns here.
        window.location.replace(signInUrlPath("/invite"));
        return;
      }
      try {
        const preview = await previewInvitation(value, controller.signal);
        if (controller.signal.aborted) return;
        if (preview.status !== "pending") {
          clearStashedToken(window.sessionStorage);
          setState({ phase: "problem", problem: problemForStatus(preview.status) });
          return;
        }
        setState({ phase: "preview", preview, userId, accepting: false });
      } catch (error) {
        if (controller.signal.aborted) return;
        const problem = problemForError(error);
        if (!problem.keepToken) clearStashedToken(window.sessionStorage);
        setState({ phase: "problem", problem });
      }
    }
    void run();
    return () => controller.abort();
  }, [router, attempt]);

  const accept = useCallback(async () => {
    if (state.phase !== "preview" || !token.current) return;
    const { userId } = state;
    setState({ ...state, accepting: true });
    try {
      const result = await acceptInvitation(token.current);
      clearStashedToken(window.sessionStorage);
      token.current = null;
      writeSelectedWorkspaceId(userId, result.workspace.id, window.localStorage);
      await queryClient.invalidateQueries({ queryKey: queryKeys.bootstrap(userId) });
      setState({ phase: "joined" });
      router.replace("/pages");
    } catch (error) {
      const problem = problemForError(error);
      if (!problem.keepToken) clearStashedToken(window.sessionStorage);
      setState({ phase: "problem", problem });
    }
  }, [state, queryClient, router]);

  if (state.phase === "checking" || state.phase === "joined") {
    return (
      <Card>
        <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
          <Spinner label="Loading invitation" />
          {state.phase === "joined" ? "Opening workspace…" : "Checking invitation…"}
        </p>
      </Card>
    );
  }

  if (state.phase === "problem") {
    const { problem } = state;
    return (
      <Card>
        <MailX className="text-destructive size-8" aria-hidden="true" />
        <div role="alert" data-testid="invite-problem" className="flex flex-col gap-1">
          <h1 className="text-xl font-semibold tracking-tight">{problem.title}</h1>
          <p className="text-muted-foreground text-sm">{problem.description}</p>
        </div>
        <div className="flex gap-2">
          {problem.keepToken ? (
            <Button variant="outline" onClick={() => setAttempt((n) => n + 1)}>
              Try again
            </Button>
          ) : null}
          <Button asChild variant="ghost">
            <Link href="/inbox">Go to Devasya</Link>
          </Button>
          {problem.keepToken ? (
            <form action="/auth/sign-out" method="post">
              <Button type="submit" variant="ghost">
                Sign out
              </Button>
            </form>
          ) : null}
        </div>
      </Card>
    );
  }

  const { preview, accepting } = state;
  return (
    <Card>
      <MailCheck className="text-accent size-8" aria-hidden="true" />
      <div className="flex flex-col gap-1">
        <h1 className="text-xl font-semibold tracking-tight">Join a workspace</h1>
        <p className="text-sm">
          You&apos;ve been invited to{" "}
          <strong data-testid="invite-workspace">{preview.workspace_name}</strong>.
        </p>
        <p className="text-muted-foreground text-sm" data-testid="invite-role">
          {ROLE_COPY[preview.role]}
        </p>
        <p className="text-muted-foreground text-xs">
          Link expires {new Date(preview.expires_at).toLocaleString()}.
        </p>
      </div>
      <Button onClick={() => void accept()} disabled={accepting}>
        {accepting ? "Joining…" : "Accept invitation"}
      </Button>
    </Card>
  );
}
