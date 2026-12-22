export type ApiErrorKind =
  | "network"
  | "http"
  | "invalid-response"
  | "unauthorized"
  | "forbidden"
  | "not-found"
  | "conflict"
  | "validation";

export interface ApiErrorOptions extends ErrorOptions {
  status?: number;
  /** Machine code from the API error envelope, e.g. `page_hierarchy_cycle`. */
  code?: string;
  requestId?: string;
}

export class ApiError extends Error {
  readonly status: number | undefined;
  readonly code: string | undefined;
  readonly requestId: string | undefined;

  constructor(
    message: string,
    readonly kind: ApiErrorKind,
    options: ApiErrorOptions = {},
  ) {
    super(message, options.cause === undefined ? undefined : { cause: options.cause });
    this.name = "ApiError";
    this.status = options.status;
    this.code = options.code;
    this.requestId = options.requestId;
  }
}

export function kindForStatus(status: number): ApiErrorKind {
  switch (status) {
    case 401:
      return "unauthorized";
    case 403:
      return "forbidden";
    case 404:
      return "not-found";
    case 409:
      return "conflict";
    case 422:
      return "validation";
    default:
      return "http";
  }
}

export function isApiError(error: unknown, kind?: ApiErrorKind): error is ApiError {
  return error instanceof ApiError && (kind === undefined || error.kind === kind);
}
