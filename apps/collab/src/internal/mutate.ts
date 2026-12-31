import * as Y from "yjs";
import { DOCUMENT_FRAGMENT } from "../projection/project.js";
import {
  CONTAINER,
  GROUP,
  HARD_BREAK,
  blockFingerprint,
  contentFingerprint,
  fragmentOf,
  idOf,
  indexDocument,
  isElement,
  plainText,
  rootGroups,
  type BlockRef,
  type DocIndex,
} from "./blocks.js";
import {
  BLOCK_TYPES,
  MAX_INSERT_TOTAL,
  type BlockSpec,
  type BlockType,
  type Conflict,
  type ConflictReason,
  type DocOp,
  type Position,
  type SpecProps,
} from "./schema.js";

/** Y.Map holding `changeset_id -> { revision?, inverse }` (idempotency records). */
export const CHANGESETS_MAP = "devasya:changesets";

const ID_PATTERN = /^[A-Za-z0-9_.:-]{1,128}$/;
const MAX_RESTORE_DEPTH = 16;

export interface RecordedChangeset {
  revision?: number;
  inverse: DocOp[];
}

export function recordedChangeset(doc: Y.Doc, changesetId: string): RecordedChangeset | null {
  const value: unknown = doc.getMap(CHANGESETS_MAP).get(changesetId);
  if (value === null || typeof value !== "object" || !("inverse" in value)) return null;
  const record = value as { inverse: unknown; revision?: unknown };
  if (!Array.isArray(record.inverse)) return null;
  return {
    inverse: record.inverse as DocOp[],
    ...(typeof record.revision === "number" ? { revision: record.revision } : {}),
  };
}

// --- node construction (match how BlockNote 0.58 writes default attributes) ------------------

type Attrs = Record<string, string | number | boolean>;

/** BlockNote props are strings, numbers and booleans; yjs types attributes as strings only. */
function setAttr(el: Y.XmlElement, key: string, value: string | number | boolean): void {
  (el as unknown as { setAttribute(k: string, v: unknown): void }).setAttribute(key, value);
}

function defaultAttributes(type: BlockType, props: SpecProps | undefined): Attrs {
  const colors: Attrs = { backgroundColor: "default", textColor: "default" };
  const base: Attrs = { ...colors, textAlignment: "left" };
  switch (type) {
    case "paragraph":
    case "bulletListItem":
    case "numberedListItem":
      return base;
    case "heading":
      return { ...base, level: props?.level ?? 1, isToggleable: false };
    case "checkListItem":
      return { ...base, checked: props?.checked ?? false };
    case "quote":
      return colors;
    case "codeBlock":
      return { language: props?.language ?? "text" };
  }
}

function propsValidFor(type: BlockType, props: SpecProps | undefined): boolean {
  if (props === undefined) return true;
  if (props.level !== undefined && type !== "heading") return false;
  if (props.checked !== undefined && type !== "checkListItem") return false;
  if (props.language !== undefined && type !== "codeBlock") return false;
  return true;
}

function inlineNodes(type: string, text: string): (Y.XmlText | Y.XmlElement)[] {
  if (text === "") return [];
  if (type === "codeBlock") return [new Y.XmlText(text)];
  const nodes: (Y.XmlText | Y.XmlElement)[] = [];
  text.split("\n").forEach((part, i) => {
    if (i > 0) nodes.push(new Y.XmlElement(HARD_BREAK));
    if (part !== "") nodes.push(new Y.XmlText(part));
  });
  return nodes;
}

function buildContent(type: BlockType, attrs: Attrs, text: string): Y.XmlElement {
  const el = new Y.XmlElement(type);
  for (const [key, value] of Object.entries(attrs)) setAttr(el, key, value);
  const nodes = inlineNodes(type, text);
  if (nodes.length > 0) el.insert(0, nodes);
  return el;
}

function buildContainer(spec: BlockSpec): Y.XmlElement {
  const container = new Y.XmlElement(CONTAINER);
  container.setAttribute("id", spec.id);
  const nodes: Y.XmlElement[] = [
    buildContent(spec.type, defaultAttributes(spec.type, spec.props), spec.text),
  ];
  const children = spec.children ?? [];
  if (children.length > 0) {
    const group = new Y.XmlElement(GROUP);
    group.insert(0, children.map(buildContainer));
    nodes.push(group);
  }
  container.insert(0, nodes);
  return container;
}

function specIds(specs: BlockSpec[], into: string[] = []): string[] {
  for (const spec of specs) {
    into.push(spec.id);
    specIds(spec.children ?? [], into);
  }
  return into;
}

function specsValid(specs: BlockSpec[]): boolean {
  return specs.every((s) => propsValidFor(s.type, s.props) && specsValid(s.children ?? []));
}

// --- opaque restore payloads: a temporary Y.Doc carrying a clone of the node ------------------

function encodeNode(node: Y.XmlElement): string {
  const tmp = new Y.Doc();
  try {
    tmp.getXmlFragment(DOCUMENT_FRAGMENT).insert(0, [node.clone()]);
    return Buffer.from(Y.encodeStateAsUpdate(tmp)).toString("base64");
  } finally {
    tmp.destroy();
  }
}

interface Decoded {
  element: Y.XmlElement;
  ids: string[];
}

function containerShapeValid(container: Y.XmlElement, ids: string[], depth: number): boolean {
  if (depth > MAX_RESTORE_DEPTH) return false;
  const id = idOf(container);
  if (id === null || !ID_PATTERN.test(id)) return false;
  ids.push(id);
  let content = 0;
  for (const child of container.toArray()) {
    if (!isElement(child)) return false;
    if (child.nodeName === GROUP) {
      for (const nested of child.toArray()) {
        if (!isElement(nested) || nested.nodeName !== CONTAINER) return false;
        if (!containerShapeValid(nested, ids, depth + 1)) return false;
      }
    } else if (child.nodeName === CONTAINER) {
      return false;
    } else {
      content += 1;
    }
  }
  return content === 1;
}

/** Decodes and validates a restore payload. Returns null when it is not a well-formed node. */
function decodeNode(data: string, kind: "container" | "content"): Decoded | null {
  const tmp = new Y.Doc();
  try {
    Y.applyUpdate(tmp, new Uint8Array(Buffer.from(data, "base64")));
    const children = tmp.getXmlFragment(DOCUMENT_FRAGMENT).toArray();
    const node = children[0];
    if (children.length !== 1 || !isElement(node)) return null;
    const ids: string[] = [];
    if (kind === "container") {
      if (node.nodeName !== CONTAINER || !containerShapeValid(node, ids, 0)) return null;
    } else if (node.nodeName === CONTAINER || node.nodeName === GROUP) {
      return null;
    }
    return { element: node.clone(), ids };
  } catch {
    return null;
  } finally {
    tmp.destroy();
  }
}

// --- execution -----------------------------------------------------------------------------

class OpConflict extends Error {
  constructor(
    readonly blockId: string,
    readonly reason: ConflictReason,
  ) {
    super(reason);
  }
}

const fail = (blockId: string, reason: ConflictReason): never => {
  throw new OpConflict(blockId, reason);
};

function listIndex(ref: BlockRef): number {
  return ref.list.toArray().indexOf(ref.container);
}

function ensureRootGroup(doc: Y.Doc): Y.XmlElement {
  const existing = rootGroups(doc)[0];
  if (existing !== undefined) return existing;
  const group = new Y.XmlElement(GROUP);
  const fragment = fragmentOf(doc);
  fragment.insert(fragment.length, [group]);
  return group;
}

function nestedGroupOf(container: Y.XmlElement): Y.XmlElement {
  for (const node of container.toArray()) {
    if (isElement(node) && node.nodeName === GROUP) return node;
  }
  const group = new Y.XmlElement(GROUP);
  container.insert(container.length, [group]);
  return group;
}

function addressable(index: DocIndex, id: string): BlockRef | null {
  return index.byId.get(id) ?? null;
}

function anchorTarget(
  doc: Y.Doc,
  index: DocIndex,
  position: Position,
): { list: Y.XmlElement | Y.XmlFragment; at: number } {
  if ("at" in position) {
    const list = ensureRootGroup(doc);
    return { list, at: position.at === "start" ? 0 : list.length };
  }
  const anchorId =
    "after_block_id" in position ? position.after_block_id : position.before_block_id;
  const ref = addressable(index, anchorId);
  if (ref === null) return fail(anchorId, "anchor_missing");
  const at = listIndex(ref) + ("after_block_id" in position ? 1 : 0);
  return { list: ref.list, at };
}

interface Ctx {
  doc: Y.Doc;
  collectInverse: boolean;
}

function execInsert(ctx: Ctx, op: Extract<DocOp, { op: "insert_blocks" }>): { inverse: DocOp[] } {
  const index = indexDocument(ctx.doc);
  const ids = specIds(op.blocks);
  if (ids.length > MAX_INSERT_TOTAL || !specsValid(op.blocks)) {
    return fail(op.blocks[0]?.id ?? "", "invalid");
  }
  const seen = new Set<string>();
  for (const id of ids) {
    if (seen.has(id) || index.byId.has(id) || index.duplicateIds.has(id)) {
      return fail(id, "duplicate_id");
    }
    seen.add(id);
  }
  const target = anchorTarget(ctx.doc, index, op.position);
  target.list.insert(target.at, op.blocks.map(buildContainer));
  if (!ctx.collectInverse) return { inverse: [] };
  const after = indexDocument(ctx.doc);
  const inverse: DocOp[] = [];
  for (const block of op.blocks) {
    const ref = after.byId.get(block.id);
    if (ref === undefined) return fail(block.id, "invalid");
    inverse.push({
      op: "delete_block",
      block_id: block.id,
      expected_fingerprint: blockFingerprint(ref),
    });
  }
  return { inverse };
}

function lookup(index: DocIndex, id: string): BlockRef {
  const ref = index.byId.get(id);
  if (ref !== undefined) return ref;
  return fail(id, index.duplicateIds.has(id) ? "duplicate_id" : "missing");
}

function execUpdate(ctx: Ctx, op: Extract<DocOp, { op: "update_block" }>): { inverse: DocOp[] } {
  const ref = lookup(indexDocument(ctx.doc), op.block_id);
  if (blockFingerprint(ref) !== op.expected_fingerprint) return fail(op.block_id, "changed");
  const content = ref.content;
  if (content === null) return fail(op.block_id, "invalid");
  const currentType = content.nodeName;
  const finalType = op.block.type ?? currentType;
  const known: readonly string[] = BLOCK_TYPES;
  if (!known.includes(currentType) || !known.includes(finalType)) {
    return fail(op.block_id, "invalid");
  }
  const type = finalType as BlockType;
  if (!propsValidFor(type, op.block.props)) return fail(op.block_id, "invalid");

  const previous = ctx.collectInverse ? encodeNode(content) : "";
  const sameText = plainText(content) === op.block.text;
  const position = ref.container.toArray().indexOf(content);

  if (type === currentType) {
    for (const [key, value] of Object.entries(op.block.props ?? {})) {
      if (content.getAttribute(key) !== value) setAttr(content, key, value);
    }
    if (!sameText) {
      content.delete(0, content.length);
      const nodes = inlineNodes(type, op.block.text);
      if (nodes.length > 0) content.insert(0, nodes);
    }
  } else {
    const attrs = defaultAttributes(type, {
      ...(type === "heading" ? { level: 1 } : {}),
      ...op.block.props,
    });
    // Keep the style props both types share.
    for (const key of ["backgroundColor", "textColor", "textAlignment"]) {
      const value: unknown = content.getAttribute(key);
      if (key in attrs && typeof value === "string") attrs[key] = value;
    }
    const replacement = buildContent(type, attrs, "");
    const keepInline = sameText && type !== "codeBlock" && currentType !== "codeBlock";
    // Same text and no code block involved: keep marks and links by cloning the inline nodes.
    const inline: (Y.XmlText | Y.XmlElement)[] = keepInline
      ? content
          .toArray()
          .map((n) => (n instanceof Y.XmlText || isElement(n) ? n.clone() : null))
          .filter((n): n is Y.XmlText | Y.XmlElement => n !== null)
      : inlineNodes(type, op.block.text);
    if (inline.length > 0) replacement.insert(0, inline);
    ref.container.delete(position, 1);
    ref.container.insert(position, [replacement]);
  }
  if (!ctx.collectInverse) return { inverse: [] };
  const updated = lookup(indexDocument(ctx.doc), op.block_id);
  return {
    inverse: [
      {
        op: "restore",
        kind: "content",
        block_id: op.block_id,
        expected_content_fingerprint: contentFingerprint(updated.content),
        data: previous,
      },
    ],
  };
}

function siblingAnchor(
  ref: BlockRef,
  index: DocIndex,
): Pick<
  Extract<DocOp, { kind: "subtree" }>,
  "after_block_id" | "before_block_id" | "parent_block_id"
> {
  const siblings = ref.list
    .toArray()
    .filter((n): n is Y.XmlElement => isElement(n) && n.nodeName === CONTAINER);
  const at = siblings.indexOf(ref.container);
  const usable = (el: Y.XmlElement | undefined): string | null => {
    if (el === undefined) return null;
    const id = idOf(el);
    return id !== null && index.byId.get(id)?.container === el && ID_PATTERN.test(id) ? id : null;
  };
  const prev = usable(siblings[at - 1]);
  if (prev !== null) return { after_block_id: prev };
  const next = usable(siblings[at + 1]);
  if (next !== null) return { before_block_id: next };
  if (ref.parent === null) return { parent_block_id: null };
  const parentId = ref.parent.id;
  if (parentId !== null && index.byId.get(parentId) === ref.parent && ID_PATTERN.test(parentId)) {
    return { parent_block_id: parentId };
  }
  return fail(ref.id ?? "", "invalid");
}

function execDelete(ctx: Ctx, op: Extract<DocOp, { op: "delete_block" }>): { inverse: DocOp[] } {
  const index = indexDocument(ctx.doc);
  const ref = lookup(index, op.block_id);
  if (blockFingerprint(ref) !== op.expected_fingerprint) return fail(op.block_id, "changed");
  const inverse: DocOp[] = ctx.collectInverse
    ? [
        {
          op: "restore",
          kind: "subtree",
          block_id: op.block_id,
          ...siblingAnchor(ref, index),
          data: encodeNode(ref.container),
        },
      ]
    : [];
  const list = ref.list;
  list.delete(listIndex(ref), 1);
  // ProseMirror's schema forbids an empty blockGroup: remove it with its last block.
  if (list instanceof Y.XmlElement && !list.toArray().some(isElement)) {
    const owner = list.parent;
    if (owner instanceof Y.XmlElement || owner instanceof Y.XmlFragment) {
      owner.delete(owner.toArray().indexOf(list), 1);
    }
  }
  return { inverse };
}

function execRestoreContent(
  ctx: Ctx,
  op: Extract<DocOp, { op: "restore"; kind: "content" }>,
): { inverse: DocOp[] } {
  const ref = lookup(indexDocument(ctx.doc), op.block_id);
  const content = ref.content;
  if (content === null) return fail(op.block_id, "invalid");
  if (contentFingerprint(content) !== op.expected_content_fingerprint) {
    return fail(op.block_id, "changed");
  }
  const decoded = decodeNode(op.data, "content");
  if (decoded === null) return fail(op.block_id, "invalid");
  const previous = ctx.collectInverse ? encodeNode(content) : "";
  const position = ref.container.toArray().indexOf(content);
  ref.container.delete(position, 1);
  ref.container.insert(position, [decoded.element]);
  if (!ctx.collectInverse) return { inverse: [] };
  const updated = lookup(indexDocument(ctx.doc), op.block_id);
  return {
    inverse: [
      {
        op: "restore",
        kind: "content",
        block_id: op.block_id,
        expected_content_fingerprint: contentFingerprint(updated.content),
        data: previous,
      },
    ],
  };
}

function execRestoreSubtree(
  ctx: Ctx,
  op: Extract<DocOp, { op: "restore"; kind: "subtree" }>,
): { inverse: DocOp[] } {
  const index = indexDocument(ctx.doc);
  const decoded = decodeNode(op.data, "container");
  // ids[0] is the root: the clone is detached and must not be read.
  if (decoded === null || decoded.ids[0] !== op.block_id) return fail(op.block_id, "invalid");
  const seen = new Set<string>();
  for (const id of decoded.ids) {
    if (seen.has(id) || index.byId.has(id) || index.duplicateIds.has(id)) {
      return fail(id, "duplicate_id");
    }
    seen.add(id);
  }
  if (op.after_block_id !== undefined) {
    const target = anchorTarget(ctx.doc, index, { after_block_id: op.after_block_id });
    target.list.insert(target.at, [decoded.element]);
  } else if (op.before_block_id !== undefined) {
    const target = anchorTarget(ctx.doc, index, { before_block_id: op.before_block_id });
    target.list.insert(target.at, [decoded.element]);
  } else if (op.parent_block_id === undefined) {
    return fail(op.block_id, "invalid");
  } else if (op.parent_block_id === null) {
    ensureRootGroup(ctx.doc).insert(0, [decoded.element]);
  } else {
    const parent = addressable(index, op.parent_block_id);
    if (parent === null) return fail(op.parent_block_id, "anchor_missing");
    nestedGroupOf(parent.container).insert(0, [decoded.element]);
  }
  if (!ctx.collectInverse) return { inverse: [] };
  const restored = lookup(indexDocument(ctx.doc), op.block_id);
  return {
    inverse: [
      {
        op: "delete_block",
        block_id: op.block_id,
        expected_fingerprint: blockFingerprint(restored),
      },
    ],
  };
}

function execute(ctx: Ctx, op: DocOp): { inverse: DocOp[] } {
  switch (op.op) {
    case "insert_blocks":
      return execInsert(ctx, op);
    case "update_block":
      return execUpdate(ctx, op);
    case "delete_block":
      return execDelete(ctx, op);
    case "restore":
      return op.kind === "content" ? execRestoreContent(ctx, op) : execRestoreSubtree(ctx, op);
  }
}

function conflictBlockId(op: DocOp): string {
  switch (op.op) {
    case "insert_blocks":
      return op.blocks[0]?.id ?? "";
    default:
      return op.block_id;
  }
}

export type PlanOutcome =
  { status: "conflict"; conflicts: Conflict[] } | { status: "ok"; inverse: DocOp[] };

/**
 * Runs the operations in order on `doc`. Stops mutating after the first conflicting operation
 * of an op sequence only in the sense that the failing operation is skipped; every other
 * operation is still evaluated so the caller sees all independent conflicts. The caller must
 * run this on a scratch copy first (`dryRun`) and mutate the live document only when it
 * returned `ok`.
 */
export function runOperations(doc: Y.Doc, ops: DocOp[], collectInverse: boolean): PlanOutcome {
  const ctx: Ctx = { doc, collectInverse };
  const conflicts: Conflict[] = [];
  const inverseByOp: DocOp[][] = [];
  ops.forEach((op, i) => {
    try {
      inverseByOp.push(execute(ctx, op).inverse);
    } catch (error) {
      if (error instanceof OpConflict) {
        conflicts.push({
          index: i,
          block_id: error.blockId === "" ? conflictBlockId(op) : error.blockId,
          reason: error.reason,
        });
        return;
      }
      throw error;
    }
  });
  if (conflicts.length > 0) return { status: "conflict", conflicts };
  return { status: "ok", inverse: inverseByOp.reverse().flat() };
}

/** Copies the live document into a scratch Y.Doc (same content, independent structures). */
export function scratchCopy(doc: Y.Doc): Y.Doc {
  const copy = new Y.Doc();
  Y.applyUpdate(copy, Y.encodeStateAsUpdate(doc));
  return copy;
}
