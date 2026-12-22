import { isApiError } from "@/lib/api/errors";

/** Friendly copy for failures of delegate requests. Never includes server detail. */
export function delegateErrorMessage(error: unknown): string {
  if (isApiError(error)) {
    switch (error.code) {
      case "agent_not_configured":
        return "The agent is not set up on this server yet, so it cannot take tasks.";
      case "rate_limited":
        return "You are sending tasks too quickly. Wait a moment and try again.";
      case "too_many_active_runs":
        return "You already have the maximum number of active runs. Wait for one to finish or cancel it.";
      case "run_finished":
        return "This run already finished.";
      default:
        break;
    }
    switch (error.kind) {
      case "forbidden":
        return "You do not have access to the agent in this workspace.";
      case "not-found":
        return "That run no longer exists.";
      case "validation":
        return "Check the task text (1 to 4000 characters) and try again.";
      case "conflict":
        return "That action is not possible in the run's current state.";
      case "network":
        return "Can't reach Devasya. Check your connection and try again.";
      default:
        break;
    }
  }
  return "Something went wrong. Please try again.";
}

export const MAX_TASK_CHARS = 4000;
