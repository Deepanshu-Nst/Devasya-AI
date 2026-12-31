"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";

import {
  type CreateRunInput,
  cancelAgentRun,
  createAgentRun,
  getAgentRun,
  listAgentRuns,
  retryAgentRun,
  streamRunEvents,
} from "@/lib/api/agents";
import { isTerminalStatus, type AgentRunDetail } from "@/lib/api/agents-schemas";
import { isApiError } from "@/lib/api/errors";
import { queryKeys } from "@/lib/query-keys";

import { useWorkspaceScope, type WorkspaceScope } from "../workspace/use-workspace";
import { lastSeq, mergeEvents, type LiveEvent } from "./run-state";

function requireScope(scope: WorkspaceScope | null): WorkspaceScope {
  if (!scope) throw new Error("No workspace selected");
  return scope;
}

export function useRunHistory() {
  const scope = useWorkspaceScope();
  return useInfiniteQuery({
    queryKey: scope
      ? [...queryKeys.agentRuns(scope.userId, scope.workspaceId), "list"]
      : ["user", "pending", "agent-runs"],
    queryFn: ({ pageParam, signal }) =>
      listAgentRuns(requireScope(scope).workspaceId, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: scope !== null,
  });
}

export function useCreateRun() {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: CreateRunInput) => createAgentRun(requireScope(scope).workspaceId, input),
    onSuccess: () => {
      const s = requireScope(scope);
      void queryClient.invalidateQueries({
        queryKey: queryKeys.agentRuns(s.userId, s.workspaceId),
      });
    },
  });
}

function useRunControl(call: (workspaceId: string, runId: string) => Promise<unknown>) {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) => call(requireScope(scope).workspaceId, runId),
    onSettled: () => {
      const s = requireScope(scope);
      // The new status comes from the server, never from the click.
      void queryClient.invalidateQueries({
        queryKey: queryKeys.agentRuns(s.userId, s.workspaceId),
      });
    },
  });
}

export const useCancelRun = () => useRunControl(cancelAgentRun);
export const useRetryRun = () => useRunControl(retryAgentRun);

/** Events after which the REST detail (tool calls, changesets, result) is re-read. */
const REFETCH_ON = new Set([
  "status",
  "tool.completed",
  "changeset.proposed",
  "approval.waiting",
  "approval.resolved",
  "summary",
  "error",
  "cancelled",
  "limit.reached",
  // M6 workflows: subtask rows and the verification verdict live in the REST detail.
  "supervisor.plan",
  "subtask.started",
  "subtask.completed",
  "verification.completed",
]);

export type Connection = "idle" | "live" | "reconnecting" | "offline";

const MAX_FAILURES = 6;
const sleep = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });

/**
 * Run detail from the REST endpoint plus the real SSE event stream. The stream only carries
 * persisted events; when it cannot be kept open, the detail is polled instead (real data,
 * slower), and the connection state says so.
 */
export function useRunLive(runId: string) {
  const scope = useWorkspaceScope();
  const queryClient = useQueryClient();
  const [live, setLive] = useState<LiveEvent[]>([]);
  const [connection, setConnection] = useState<Connection>("idle");
  // After a retry the API still reports "failed" until the worker claims the run.
  const [resuming, setResuming] = useState(false);
  const cursor = useRef<number | null>(null);
  const userId = scope?.userId ?? null;
  const workspaceId = scope?.workspaceId ?? null;
  const key = useMemo(
    () => (userId && workspaceId ? queryKeys.agentRun(userId, workspaceId, runId) : null),
    [userId, workspaceId, runId],
  );

  const query = useQuery({
    queryKey: key ?? ["user", "pending", "agent-run", runId],
    queryFn: ({ signal }) => getAgentRun(requireScope(scope).workspaceId, runId, signal),
    enabled: scope !== null,
    refetchInterval: (q) => {
      const data = q.state.data as AgentRunDetail | undefined;
      return connection === "offline" && data && !isTerminalStatus(data.run.status) ? 3000 : false;
    },
  });

  const loaded = query.data !== undefined;
  const terminal = query.data ? isTerminalStatus(query.data.run.status) : false;

  useEffect(() => {
    if (!loaded || (terminal && !resuming) || !workspaceId || !key) return;
    const controller = new AbortController();
    const { signal } = controller;
    if (cursor.current === null) {
      const data = queryClient.getQueryData<AgentRunDetail>(key);
      cursor.current = data ? lastSeq(data.events) : 0;
    }
    let pending: ReturnType<typeof setTimeout> | null = null;
    const scheduleRefetch = () => {
      if (pending) return;
      pending = setTimeout(() => {
        pending = null;
        void queryClient.invalidateQueries({ queryKey: key });
      }, 120);
    };

    void (async () => {
      let failures = 0;
      let gotEvents = false;
      while (!signal.aborted) {
        try {
          let first = true;
          for await (const event of streamRunEvents(
            workspaceId,
            runId,
            cursor.current ?? 0,
            signal,
          )) {
            if (first) {
              first = false;
              failures = 0;
              setConnection("live");
            }
            gotEvents = true;
            cursor.current = Math.max(cursor.current ?? 0, event.seq);
            setLive((current) => mergeEvents(current, [event]));
            if (REFETCH_ON.has(event.type)) scheduleRefetch();
          }
          if (signal.aborted) return;
          // The server ends the stream after a terminal status.
          await queryClient.refetchQueries({ queryKey: key });
          const data = queryClient.getQueryData<AgentRunDetail>(key);
          if (!data) return;
          if (resuming && !isTerminalStatus(data.run.status)) {
            setResuming(false); // restarts this effect with the normal (non-terminal) rules
            return;
          }
          if (isTerminalStatus(data.run.status) && (!resuming || gotEvents)) return;
          await sleep(1000, signal);
        } catch (error) {
          if (signal.aborted) return;
          if (isApiError(error, "not-found")) return;
          failures += 1;
          if (failures >= MAX_FAILURES) {
            setConnection("offline");
            return;
          }
          setConnection("reconnecting");
          await sleep(Math.min(5000, 500 * 2 ** failures), signal);
        }
      }
    })();

    return () => {
      controller.abort();
      if (pending) clearTimeout(pending);
    };
  }, [loaded, terminal, resuming, workspaceId, key, runId, queryClient]);

  const events = useMemo(
    () => mergeEvents(query.data?.events ?? [], live),
    [query.data?.events, live],
  );
  const resume = () => setResuming(true);
  return { query, events, connection, resume };
}
