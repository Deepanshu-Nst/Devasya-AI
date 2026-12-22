import type { IncomingMessage, ServerResponse } from "node:http";
import type { ZodError } from "zod";
import type { Queryable } from "../db.js";
import {
  InvalidDocumentNameError,
  formatDocumentName,
  parseDocumentName,
  type DocumentRef,
} from "../document-name.js";
import type { Logger } from "../logger.js";
import { errorClass, type ErrorReporter } from "../observability.js";
import {
  JtiCache,
  loadPageAccess,
  verifyInternalToken,
  type InternalOp,
  type MemberRole,
  type VerifiedClaims,
} from "./auth.js";
import { InternalApiError, unauthorized } from "./errors.js";
import { MAX_BODY_BYTES, applyRequestSchema, snapshotRequestSchema } from "./schema.js";
import type { DocumentService } from "./service.js";

const PREFIX = "/internal/v1/";
const ROUTES: Record<string, InternalOp> = {
  "/internal/v1/documents/snapshot": "snapshot",
  "/internal/v1/documents/apply": "apply",
};

export interface InternalApiDeps {
  secret: string;
  db: Queryable;
  service: DocumentService;
  logger: Logger;
  reporter: ErrorReporter;
  jtiCache?: JtiCache;
  now?: () => number;
}

export interface InternalApi {
  /** Handles `/internal/v1/*`. Resolves false when the request is not for this API. */
  handle(request: IncomingMessage, response: ServerResponse): Promise<boolean>;
}

function send(response: ServerResponse, status: number, body: unknown, close = false): void {
  response.writeHead(status, {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
    ...(close ? { Connection: "close" } : {}),
  });
  response.end(JSON.stringify(body));
}

async function readBody(request: IncomingMessage): Promise<Buffer> {
  const declared = request.headers["content-length"];
  if (declared !== undefined && Number(declared) > MAX_BODY_BYTES) {
    throw new InternalApiError(413, "payload_too_large", "Request body is too large");
  }
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of request) {
    const buffer = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk as string);
    size += buffer.length;
    if (size > MAX_BODY_BYTES) {
      throw new InternalApiError(413, "payload_too_large", "Request body is too large");
    }
    chunks.push(buffer);
  }
  return Buffer.concat(chunks);
}

function issues(error: ZodError): string {
  const parts = error.issues.slice(0, 5).map((i) => `${i.path.join(".") || "(root)"}: ${i.code}`);
  return `Invalid request body (${parts.join("; ")})`;
}

function parseJson(raw: Buffer): unknown {
  try {
    return JSON.parse(raw.toString("utf8")) as unknown;
  } catch {
    throw new InternalApiError(400, "invalid_request", "Body must be valid JSON");
  }
}

export function createInternalApi(deps: InternalApiDeps): InternalApi {
  const key = new TextEncoder().encode(deps.secret);
  const jtis = deps.jtiCache ?? new JtiCache(deps.now);
  const now = deps.now ?? Date.now;
  const { logger, reporter, db, service } = deps;

  async function authorize(
    claims: VerifiedClaims,
  ): Promise<{ ref: DocumentRef; role: MemberRole; archived: boolean }> {
    let ref: DocumentRef;
    try {
      ref = parseDocumentName(formatDocumentName({ workspaceId: claims.ws, pageId: claims.page }));
    } catch (error) {
      if (error instanceof InvalidDocumentNameError) {
        throw new InternalApiError(400, "invalid_request", "Invalid workspace or page id");
      }
      throw error;
    }
    const access = await loadPageAccess(db, claims.sub, ref.workspaceId, ref.pageId);
    // Non-members learn nothing about the page.
    if (access?.role == null) throw new InternalApiError(404, "not_found", "Page not found");
    if (claims.op === "apply") {
      if (access.role === "viewer") {
        throw new InternalApiError(403, "forbidden", "Editing requires the owner or editor role");
      }
      if (access.archived) {
        throw new InternalApiError(409, "page_archived", "The page is archived");
      }
    }
    return { ref, role: access.role, archived: access.archived };
  }

  async function process(
    request: IncomingMessage,
    expectedOp: InternalOp,
  ): Promise<{ status: number; body: unknown; fields: Record<string, unknown> }> {
    const contentType = request.headers["content-type"];
    if (typeof contentType !== "string" || !/^application\/json\s*(;|$)/i.test(contentType)) {
      throw new InternalApiError(400, "invalid_request", "Content-Type must be application/json");
    }
    if (typeof request.headers.authorization !== "string")
      throw unauthorized("missing_authorization");
    const raw = await readBody(request);
    const claims = await verifyInternalToken(request.headers.authorization, raw, key, now());
    if (claims.op !== expectedOp) throw unauthorized("op_mismatch");
    const json = parseJson(raw);
    const fields: Record<string, unknown> = { op: expectedOp, userId: claims.sub };

    if (expectedOp === "snapshot") {
      const parsed = snapshotRequestSchema.safeParse(json);
      if (!parsed.success) throw new InternalApiError(400, "invalid_request", issues(parsed.error));
      const body = parsed.data;
      if (
        body.user_id !== claims.sub ||
        body.workspace_id !== claims.ws ||
        body.page_id !== claims.page
      ) {
        throw unauthorized("claims_mismatch");
      }
      if (!jtis.claim(claims.jti)) throw unauthorized("replayed_jti");
      const { ref, role } = await authorize(claims);
      Object.assign(fields, { workspaceId: ref.workspaceId, pageId: ref.pageId });
      const result = await service.snapshot(ref, { userId: claims.sub, role });
      fields["blocks"] = result.blocks.length;
      return { status: 200, body: result, fields };
    }

    const parsed = applyRequestSchema.safeParse(json);
    if (!parsed.success) throw new InternalApiError(400, "invalid_request", issues(parsed.error));
    const body = parsed.data;
    if (
      body.user_id !== claims.sub ||
      body.workspace_id !== claims.ws ||
      body.page_id !== claims.page
    ) {
      throw unauthorized("claims_mismatch");
    }
    if (!jtis.claim(claims.jti)) throw unauthorized("replayed_jti");
    const { ref, role } = await authorize(claims);
    Object.assign(fields, {
      workspaceId: ref.workspaceId,
      pageId: ref.pageId,
      changesetId: body.changeset_id,
      operations: body.operations.length,
    });
    const result = await service.apply(
      ref,
      { userId: claims.sub, role },
      body.changeset_id,
      body.operations,
    );
    fields["status"] = result.status;
    return { status: 200, body: result, fields };
  }

  return {
    async handle(request, response) {
      const path = (request.url ?? "").split("?")[0] ?? "";
      if (!path.startsWith(PREFIX)) return false;
      const started = Date.now();
      const expectedOp = ROUTES[path];
      let status = 404;
      let fields: Record<string, unknown> = {};
      try {
        if (expectedOp === undefined || request.method !== "POST") {
          throw new InternalApiError(404, "not_found", "Not found");
        }
        const result = await process(request, expectedOp);
        status = result.status;
        fields = result.fields;
        send(response, status, result.body);
      } catch (error) {
        if (error instanceof InternalApiError) {
          status = error.status;
          fields = {
            ...fields,
            code: error.code,
            ...(error.reason === undefined ? {} : { reason: error.reason }),
          };
          send(
            response,
            status,
            { error: { code: error.code, message: error.message } },
            status === 413,
          );
        } else {
          status = 500;
          fields = { ...fields, errorClass: errorClass(error) };
          reporter.capture(error, { operation: "internal_api" });
          send(response, 500, { error: { code: "internal_error", message: "Internal error" } });
        }
      }
      logger.info("internal request", {
        ...fields,
        route: expectedOp ?? "unknown",
        status,
        durationMs: Date.now() - started,
      });
      return true;
    },
  };
}
