"use client";

import { useQuery } from "@tanstack/react-query";

import { cn } from "@devasya/ui/lib/utils";

import { fetchHealth } from "@/lib/api/health";
import { env } from "@/lib/env";

export type ApiState = "checking" | "reachable" | "unreachable";

const DOT_STYLES: Record<ApiState, string> = {
  checking: "bg-muted-foreground/50",
  reachable: "bg-emerald-500",
  unreachable: "bg-destructive",
};

const LABELS: Record<ApiState, string> = {
  checking: "Checking API…",
  reachable: "API reachable",
  unreachable: "API unreachable",
};

export function useApiHealth() {
  const query = useQuery({
    queryKey: ["api", "health", env.NEXT_PUBLIC_API_BASE_URL],
    queryFn: ({ signal }) => fetchHealth(env.NEXT_PUBLIC_API_BASE_URL, signal),
    refetchInterval: 30_000,
  });
  const state: ApiState = query.isSuccess
    ? "reachable"
    : query.isError
      ? "unreachable"
      : "checking";
  return { state, data: query.data, error: query.error };
}

export interface ApiStatusProps {
  /** "compact" shows only the dot and label; "detail" adds service info or the error. */
  variant?: "compact" | "dot" | "detail";
  className?: string;
}

export function ApiStatus({ variant = "compact", className }: ApiStatusProps) {
  const { state, data, error } = useApiHealth();
  const label = LABELS[state];

  return (
    <div
      role="status"
      aria-label={variant === "dot" ? label : undefined}
      title={variant === "dot" ? label : undefined}
      data-state={state}
      className={cn("text-muted-foreground flex items-start gap-2 text-xs", className)}
    >
      <span
        aria-hidden="true"
        className={cn("mt-1 size-2 shrink-0 rounded-full", DOT_STYLES[state])}
      />
      {variant === "dot" ? null : (
        <span className="flex flex-col gap-0.5">
          <span className="text-foreground font-medium">{label}</span>
          {variant === "detail" ? (
            <span>
              {state === "reachable" && data
                ? `${data.service} v${data.version} (${data.environment})`
                : state === "unreachable" && error
                  ? error.message
                  : `Contacting ${env.NEXT_PUBLIC_API_BASE_URL}`}
            </span>
          ) : null}
        </span>
      )}
    </div>
  );
}

/** Nothing while the API is reachable; an alert as soon as it is not. */
export function ApiUnreachableAlert({ collapsed = false }: { collapsed?: boolean }) {
  const { state } = useApiHealth();
  if (state !== "unreachable") return null;
  return (
    <div
      role="alert"
      data-testid="api-unreachable"
      title={collapsed ? "Can't reach Devasya. Changes may not be saved." : undefined}
      className={cn(
        "border-destructive/30 bg-destructive/10 text-destructive flex items-start gap-2 rounded-md border text-xs",
        collapsed ? "justify-center p-1.5" : "px-2.5 py-2",
      )}
    >
      <span aria-hidden="true" className="bg-destructive mt-1 size-2 shrink-0 rounded-full" />
      {collapsed ? (
        <span className="sr-only">Can&apos;t reach Devasya. Changes may not be saved.</span>
      ) : (
        <span>
          Can&apos;t reach Devasya. Changes may not be saved until the connection is back.
        </span>
      )}
    </div>
  );
}
