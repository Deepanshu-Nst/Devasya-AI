const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

/** Contract section 5: `workspace/{workspace_uuid}/page/{page_uuid}`, lowercase UUIDs. */
export const DOCUMENT_NAME_PATTERN = new RegExp(`^workspace/${UUID}/page/${UUID}$`);

export function buildDocumentName(workspaceId: string, pageId: string): string {
  return `workspace/${workspaceId}/page/${pageId}`;
}

/** True when the name is well-formed and belongs to exactly this workspace and page. */
export function isValidDocumentName(
  documentName: string,
  workspaceId: string,
  pageId: string,
): boolean {
  return (
    DOCUMENT_NAME_PATTERN.test(documentName) &&
    documentName === buildDocumentName(workspaceId, pageId)
  );
}
