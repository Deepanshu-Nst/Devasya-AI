import { isApiError } from "@/lib/api/errors";
import type { InvitationStatus } from "@/lib/api/members-schemas";

export type InviteProblem = {
  title: string;
  description: string;
  /** The stored token is still useful (e.g. the user may sign in with another account). */
  keepToken: boolean;
};

const GONE: InviteProblem = {
  title: "Invitation not found",
  description:
    "This invitation link is not valid. It may have been used by someone else or mistyped. Ask the workspace owner for a new link.",
  keepToken: false,
};

export function problemForStatus(status: Exclude<InvitationStatus, "pending">): InviteProblem {
  switch (status) {
    case "expired":
      return {
        title: "Invitation expired",
        description: "This invitation has expired. Ask the workspace owner to send a new one.",
        keepToken: false,
      };
    case "revoked":
      return {
        title: "Invitation revoked",
        description: "The workspace owner revoked this invitation. Ask them for a new link.",
        keepToken: false,
      };
    case "accepted":
      return {
        title: "Invitation already used",
        description:
          "This invitation was already accepted. Ask the workspace owner for a new link.",
        keepToken: false,
      };
  }
}

/** Maps API failures from preview/accept to user-facing copy (codes: contract section 3). */
export function problemForError(error: unknown): InviteProblem {
  if (isApiError(error)) {
    switch (error.code) {
      case "invitation_not_found":
        return GONE;
      case "invitation_expired":
        return problemForStatus("expired");
      case "invitation_revoked":
        return problemForStatus("revoked");
      case "invitation_email_mismatch":
        return {
          title: "Wrong account",
          description:
            "This invitation was sent to a different e-mail address than the one you are signed in with. Sign in with the invited account, then open the link again.",
          keepToken: true,
        };
      case "email_not_verified":
        return {
          title: "E-mail not verified",
          description:
            "Your account's e-mail address is not verified yet. Verify it with your sign-in provider, then try again.",
          keepToken: true,
        };
      case "auth_unavailable":
        return {
          title: "Verification unavailable",
          description: "We couldn't verify your e-mail address right now. Try again in a moment.",
          keepToken: true,
        };
      default:
        break;
    }
    if (error.kind === "not-found") return GONE;
    if (error.kind === "network") {
      return {
        title: "Can't reach Devasya",
        description: "Check your connection and try again.",
        keepToken: true,
      };
    }
  }
  return {
    title: "Something went wrong",
    description: "We couldn't process this invitation. Please try again.",
    keepToken: true,
  };
}
