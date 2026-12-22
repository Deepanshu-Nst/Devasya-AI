"use client";

import { useQuery } from "@tanstack/react-query";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { bootstrap } from "@/lib/api/endpoints";
import type { UserProfile, WorkspaceSummary } from "@/lib/api/schemas";
import { queryKeys } from "@/lib/query-keys";

import { useSessionUser } from "../auth/session-provider";
import { endAllVoiceSessions } from "../talk/session-registry";
import {
  readSelectedWorkspaceId,
  resolveWorkspace,
  writeSelectedWorkspaceId,
} from "./selected-workspace";

export type WorkspaceState =
  | { status: "loading" }
  | { status: "error"; error: Error; retry: () => void }
  | {
      status: "ready";
      profile: UserProfile;
      workspace: WorkspaceSummary;
      workspaces: WorkspaceSummary[];
      selectWorkspace: (id: string) => void;
    };

const WorkspaceContext = createContext<WorkspaceState | null>(null);

/** Runs POST /me/bootstrap once the user is known and exposes the selected workspace. */
export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const user = useSessionUser();
  const query = useQuery({
    queryKey: queryKeys.bootstrap(user.id),
    queryFn: ({ signal }) => bootstrap(signal),
    staleTime: 5 * 60_000,
  });

  const [storedId, setStoredId] = useState<string | null>(null);
  useEffect(() => {
    // Read after mount so server and first client render match.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setStoredId(readSelectedWorkspaceId(user.id, window.localStorage));
  }, [user.id]);

  const data = query.data;
  const workspace = data
    ? resolveWorkspace(data.workspaces, data.default_workspace_id, storedId)
    : null;

  useEffect(() => {
    if (workspace) writeSelectedWorkspaceId(user.id, workspace.id, window.localStorage);
  }, [user.id, workspace]);

  const selectWorkspace = useCallback(
    (id: string) => {
      // A voice session belongs to one workspace: close it before the scope changes.
      endAllVoiceSessions();
      setStoredId(id);
      writeSelectedWorkspaceId(user.id, id, window.localStorage);
    },
    [user.id],
  );
  const refetch = query.refetch;

  const value = useMemo<WorkspaceState>(() => {
    if (data && workspace) {
      return {
        status: "ready",
        profile: data.user,
        workspace,
        workspaces: data.workspaces,
        selectWorkspace,
      };
    }
    if (query.isError) {
      return { status: "error", error: query.error, retry: () => void refetch() };
    }
    if (data) {
      return {
        status: "error",
        error: new Error("No workspace is available for this account"),
        retry: () => void refetch(),
      };
    }
    return { status: "loading" };
  }, [data, workspace, query.isError, query.error, selectWorkspace, refetch]);

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspaceState(): WorkspaceState {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspaceState must be used inside <WorkspaceProvider>");
  return value;
}

/** Like `useWorkspaceState`, but null outside a provider (shared shell parts, tests). */
export function useOptionalWorkspaceState(): WorkspaceState | null {
  return useContext(WorkspaceContext);
}
