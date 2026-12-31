import { isApiError } from "@/lib/api/errors";

/** Friendly copy for failures of delegate requests. Never includes server detail. */
export function delegateErrorMessage(error: unknown): string {
  if (isApiError(error)) {
    switch (error.code) {
      case "agent_not_configured":
        return "Devasya can't take tasks on this server yet. An administrator can set it up in Settings, Advanced.";
      case "rate_limited":
        return "You are sending tasks too quickly. Wait a moment and try again.";
      case "too_many_active_runs":
        return "You already have the maximum number of tasks running. Wait for one to finish or cancel it.";
      case "run_finished":
        return "This task already finished.";
      default:
        break;
    }
    switch (error.kind) {
      case "forbidden":
        return "You can't give Devasya tasks in this workspace.";
      case "not-found":
        return "That task no longer exists.";
      case "validation":
        return "Check the task text (1 to 4000 characters) and try again.";
      case "conflict":
        return "That isn't possible while the task is in this state.";
      case "network":
        return "Can't reach Devasya. Check your connection and try again.";
      default:
        break;
    }
  }
  return "Something went wrong. Please try again.";
}

export const MAX_TASK_CHARS = 4000;
