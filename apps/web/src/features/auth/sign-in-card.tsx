"use client";

import { AlertCircle, Info, MessageCircle, Mic, Sparkles, type LucideIcon } from "lucide-react";
import { useState } from "react";

import { BrandMark } from "@devasya/ui/components/brand-mark";
import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import { startGoogleSignIn } from "./oauth";

export interface SignInCardProps {
  /** Already validated, same-origin relative path. */
  nextPath: string;
  errorMessage: string | null;
  noticeMessage: string | null;
  configured: boolean;
  /** Injected for tests. */
  onSignIn?: (nextPath: string) => Promise<string | null>;
}

function GoogleMark() {
  return (
    <svg viewBox="0 0 24 24" className="size-4" aria-hidden="true">
      <path
        fill="#4285F4"
        d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.5h6.5a5.6 5.6 0 0 1-2.4 3.7v3h3.9c2.3-2.1 3.5-5.2 3.5-8.9Z"
      />
      <path
        fill="#34A853"
        d="M12 24c3.2 0 6-1.1 8-2.9l-3.9-3c-1.1.7-2.5 1.2-4.1 1.2-3.1 0-5.8-2.1-6.7-5H1.3v3.1A12 12 0 0 0 12 24Z"
      />
      <path fill="#FBBC05" d="M5.3 14.3a7.2 7.2 0 0 1 0-4.6V6.6H1.3a12 12 0 0 0 0 10.8l4-3.1Z" />
      <path
        fill="#EA4335"
        d="M12 4.8c1.8 0 3.3.6 4.6 1.8l3.4-3.4A12 12 0 0 0 1.3 6.6l4 3.1c.9-2.8 3.6-4.9 6.7-4.9Z"
      />
    </svg>
  );
}

const PILLARS: readonly { icon: LucideIcon; label: string }[] = [
  { icon: Mic, label: "Speak or type" },
  { icon: MessageCircle, label: "Answers from your pages" },
  { icon: Sparkles, label: "Changes you approve" },
];

export function SignInCard({
  nextPath,
  errorMessage,
  noticeMessage,
  configured,
  onSignIn = startGoogleSignIn,
}: SignInCardProps) {
  const [loading, setLoading] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const error = localError ?? errorMessage;

  async function handleClick() {
    setLoading(true);
    setLocalError(null);
    try {
      const failure = await onSignIn(nextPath);
      if (failure) {
        setLocalError(failure);
        setLoading(false);
      }
      // On success the browser is navigating to the provider; keep the loading state.
    } catch {
      setLocalError("Could not start Google sign-in. Please try again.");
      setLoading(false);
    }
  }

  return (
    <div className="bg-surface/85 supports-[backdrop-filter]:bg-surface/70 relative w-full max-w-sm rounded-3xl border p-8 shadow-md backdrop-blur-xl">
      <div className="flex flex-col items-center gap-3 text-center">
        <span className="relative mb-1 flex">
          <span
            aria-hidden="true"
            className="bg-brand-gradient animate-glow absolute -inset-2 rounded-2xl opacity-60 blur-xl"
          />
          <BrandMark className="relative size-12 drop-shadow-md" />
        </span>
        <h1 className="text-2xl font-semibold tracking-tight">Devasya</h1>
        <p className="text-foreground text-sm font-medium">
          The workspace that keeps itself up to date.
        </p>
        <p className="text-brand-gradient text-base font-semibold tracking-tight">
          Talk. Ask. Delegate.
        </p>
      </div>

      <ul className="mt-6 flex flex-col gap-2">
        {PILLARS.map((pillar) => (
          <li
            key={pillar.label}
            className="text-muted-foreground bg-surface-muted/70 flex items-center gap-3 rounded-xl px-3 py-2 text-sm"
          >
            <span className="bg-accent-subtle text-accent flex size-7 shrink-0 items-center justify-center rounded-lg">
              <pillar.icon className="size-3.5" aria-hidden="true" />
            </span>
            {pillar.label}
          </li>
        ))}
      </ul>

      <div className="mt-6 flex flex-col gap-3">
        {noticeMessage ? (
          <p
            role="status"
            className="bg-accent-subtle text-accent flex items-start gap-2 rounded-md px-3 py-2 text-sm"
          >
            <Info className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            {noticeMessage}
          </p>
        ) : null}
        {error ? (
          <p
            role="alert"
            className="text-destructive border-destructive/30 flex items-start gap-2 rounded-md border px-3 py-2 text-sm"
          >
            <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            {error}
          </p>
        ) : null}
        <Button
          type="button"
          variant="outline"
          size="lg"
          className="hover:shadow-glow h-11 w-full rounded-xl"
          disabled={loading || !configured}
          aria-busy={loading}
          onClick={() => void handleClick()}
        >
          {loading ? <Spinner label="Redirecting to Google" /> : <GoogleMark />}
          {loading ? "Redirecting…" : "Continue with Google"}
        </Button>
        {configured ? null : (
          <p className="text-muted-foreground text-center text-xs">
            Sign-in is not configured for this environment.
          </p>
        )}
      </div>
    </div>
  );
}
