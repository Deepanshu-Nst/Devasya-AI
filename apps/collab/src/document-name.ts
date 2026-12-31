const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

/** Contract section 5: `workspace/{uuid}/page/{uuid}`, lowercase canonical UUIDs. */
export const DOCUMENT_NAME_PATTERN = new RegExp(`^workspace/(${UUID})/page/(${UUID})$`);
export const UUID_PATTERN = new RegExp(`^${UUID}$`);

export interface DocumentRef {
  workspaceId: string;
  pageId: string;
}

export class InvalidDocumentNameError extends Error {
  constructor() {
    super("Invalid document name");
    this.name = "InvalidDocumentNameError";
  }
}

/** Pure syntactic check. Must run before any database access. */
export function parseDocumentName(name: unknown): DocumentRef {
  if (typeof name !== "string" || name.length > 120) throw new InvalidDocumentNameError();
  const match = DOCUMENT_NAME_PATTERN.exec(name);
  const workspaceId = match?.[1];
  const pageId = match?.[2];
  if (workspaceId === undefined || pageId === undefined) throw new InvalidDocumentNameError();
  return { workspaceId, pageId };
}

export function formatDocumentName(ref: DocumentRef): string {
  return `workspace/${ref.workspaceId}/page/${ref.pageId}`;
}
