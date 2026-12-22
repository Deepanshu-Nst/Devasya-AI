"use client";

import { useSessionUser } from "../auth/session-provider";
import { useWorkspaceState } from "./workspace-provider";

export interface WorkspaceScope {
  userId: string;
  workspaceId: string;
  role: "owner" | "editor" | "viewer";
}

/** The signed-in user and selected workspace, or null while bootstrap is pending/failed. */
export function useWorkspaceScope(): WorkspaceScope | null {
  const user = useSessionUser();
  const state = useWorkspaceState();
  if (state.status !== "ready") return null;
  return { userId: user.id, workspaceId: state.workspace.id, role: state.workspace.role };
}

export function canEditRole(role: WorkspaceScope["role"]): boolean {
  return role === "owner" || role === "editor";
}
