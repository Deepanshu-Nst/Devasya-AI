export type InternalErrorCode =
  | "invalid_request"
  | "unauthorized"
  | "forbidden"
  | "not_found"
  | "page_archived"
  | "payload_too_large"
  | "internal_error";

/** An error that maps to one HTTP response of the internal API. The message is client-safe. */
export class InternalApiError extends Error {
  constructor(
    readonly status: 400 | 401 | 403 | 404 | 409 | 413 | 500,
    readonly code: InternalErrorCode,
    message: string,
    /** Log-only detail (a category, never a secret, token or document text). */
    readonly reason?: string,
  ) {
    super(message);
    this.name = "InternalApiError";
  }
}

export const unauthorized = (reason: string): InternalApiError =>
  new InternalApiError(401, "unauthorized", "Invalid or missing credentials", reason);
