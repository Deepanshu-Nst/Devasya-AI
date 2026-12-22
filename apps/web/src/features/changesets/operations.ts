const MAX_ARGS_CHARS = 400;

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function position(value: unknown): string {
  if (typeof value !== "object" || value === null) return "";
  const p = value as Record<string, unknown>;
  if (p.at === "start") return "at the start";
  if (p.at === "end") return "at the end";
  if (p.after_block_id) return "after a block";
  if (p.before_block_id) return "before a block";
  return "";
}

/** One readable line per stored operation. Raw collab restore data is never shown. */
export function describeOperation(op: Record<string, unknown>): string {
  switch (op.op) {
    case "insert_blocks": {
      const blocks = Array.isArray(op.blocks) ? op.blocks.length : 0;
      const where = position(op.position);
      return `Insert ${blocks} ${blocks === 1 ? "block" : "blocks"}${where ? ` ${where}` : ""}`;
    }
    case "update_block":
      return "Change the text of one block";
    case "delete_block":
      return "Delete one block";
    case "restore":
      return "Restore previous content (undo)";
    case "create_page":
      return `Create page "${text(op.title)}"`;
    case "rename_page":
      return `Rename page to "${text(op.title)}"`;
    case "move_page":
      return op.new_parent_page_id ? "Move page under another page" : "Move page to the top level";
    case "archive_page":
      return "Archive page";
    case "restore_page":
      return "Restore archived page";
    default:
      if (typeof op.tool === "string") return `Call external tool ${op.tool}`;
      return "Operation";
  }
}

/** Arguments of an external tool call, shortened, for the approver to read. */
export function externalArguments(op: Record<string, unknown>): string | null {
  if (typeof op.tool !== "string" || op.arguments === undefined) return null;
  const json = JSON.stringify(op.arguments);
  return json.length > MAX_ARGS_CHARS ? `${json.slice(0, MAX_ARGS_CHARS)}…` : json;
}
