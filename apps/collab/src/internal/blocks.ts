import { createHash } from "node:crypto";
import * as Y from "yjs";
import { DOCUMENT_FRAGMENT } from "../projection/project.js";
import { canonicalJson, cleanJson, sanitize } from "../projection/text.js";
import { BLOCK_TYPES, MAX_TEXT } from "./schema.js";

/*
 * BlockNote 0.58 layout (see src/projection/read-fragment.ts):
 *   XmlFragment "document-store" > blockGroup > blockContainer{id} > <content node>(props) > XmlText
 *   nested children: blockContainer > blockGroup > blockContainer ...
 */
export const GROUP = "blockGroup";
export const CONTAINER = "blockContainer";
export const HARD_BREAK = "hardBreak";

/** BlockNote props equal to the schema default carry no information. */
const DEFAULT_PROPS: Record<string, unknown> = {
  backgroundColor: "default",
  textColor: "default",
  textAlignment: "left",
  isToggleable: false,
  checked: false,
  language: "text",
  name: "",
  caption: "",
  colspan: 1,
  rowspan: 1,
};

const SIMPLE_TYPES: ReadonlySet<string> = new Set(BLOCK_TYPES);

export function isElement(node: unknown): node is Y.XmlElement {
  return node instanceof Y.XmlElement;
}

export function cleanProps(attributes: Record<string, unknown>): Record<string, unknown> {
  const cleaned = cleanJson(attributes) as Record<string, unknown>;
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(cleaned)) {
    if (key in DEFAULT_PROPS && DEFAULT_PROPS[key] === value) continue;
    out[key] = value;
  }
  return out;
}

export interface BlockRef {
  container: Y.XmlElement;
  /** The `id` attribute when it is a non-empty string. */
  id: string | null;
  /** The content node (paragraph, heading, ...), when present. */
  content: Y.XmlElement | null;
  /** The blockGroup (or the document fragment) that holds the container. */
  list: Y.XmlElement | Y.XmlFragment;
  parent: BlockRef | null;
  depth: number;
  children: BlockRef[];
}

export interface DocIndex {
  roots: BlockRef[];
  /** Pre-order. */
  all: BlockRef[];
  /** Addressable blocks: ids that occur exactly once. */
  byId: Map<string, BlockRef>;
  /** Ids that occur more than once. */
  duplicateIds: Set<string>;
}

function containersOf(list: Y.XmlElement | Y.XmlFragment): Y.XmlElement[] {
  const out: Y.XmlElement[] = [];
  for (const node of list.toArray()) {
    if (!isElement(node)) continue;
    if (node.nodeName === CONTAINER) out.push(node);
    else if (node.nodeName === GROUP) out.push(...containersOf(node));
  }
  return out;
}

function contentOf(container: Y.XmlElement): Y.XmlElement | null {
  for (const node of container.toArray()) {
    if (isElement(node) && node.nodeName !== GROUP && node.nodeName !== CONTAINER) return node;
  }
  return null;
}

function nestedGroups(container: Y.XmlElement): Y.XmlElement[] {
  return container.toArray().filter((n): n is Y.XmlElement => isElement(n) && n.nodeName === GROUP);
}

export function idOf(container: Y.XmlElement): string | null {
  const raw: unknown = container.getAttribute("id");
  return typeof raw === "string" && raw !== "" ? raw : null;
}

export function fragmentOf(doc: Y.Doc): Y.XmlFragment {
  return doc.getXmlFragment(DOCUMENT_FRAGMENT);
}

/** The blockGroup elements directly under the fragment. */
export function rootGroups(doc: Y.Doc): Y.XmlElement[] {
  return fragmentOf(doc)
    .toArray()
    .filter((n): n is Y.XmlElement => isElement(n) && n.nodeName === GROUP);
}

export function indexDocument(doc: Y.Doc): DocIndex {
  const index: DocIndex = { roots: [], all: [], byId: new Map(), duplicateIds: new Set() };
  const seen = new Set<string>();
  const walk = (
    list: Y.XmlElement | Y.XmlFragment,
    containers: Y.XmlElement[],
    parent: BlockRef | null,
    depth: number,
  ): BlockRef[] => {
    const refs: BlockRef[] = [];
    for (const container of containers) {
      const ref: BlockRef = {
        container,
        id: idOf(container),
        content: contentOf(container),
        list: container.parent instanceof Y.XmlElement ? container.parent : list,
        parent,
        depth,
        children: [],
      };
      refs.push(ref);
      index.all.push(ref);
      if (ref.id !== null) {
        if (seen.has(ref.id)) {
          index.duplicateIds.add(ref.id);
          index.byId.delete(ref.id);
        } else {
          seen.add(ref.id);
          index.byId.set(ref.id, ref);
        }
      }
      for (const group of nestedGroups(container)) {
        ref.children.push(...walk(group, containersOf(group), ref, depth + 1));
      }
    }
    return refs;
  };
  const fragment = fragmentOf(doc);
  index.roots = walk(fragment, containersOf(fragment), null, 0);
  return index;
}

// --- inline content -------------------------------------------------------------------------

interface DeltaOp {
  insert?: unknown;
  attributes?: Record<string, unknown>;
}

interface InlineSummary {
  text: string;
  /** Any mark, link, embed or non-hardBreak inline element: not safely rewritable as plain text. */
  rich: boolean;
}

function readInline(node: Y.XmlElement | Y.XmlText, into: InlineSummary): void {
  if (node instanceof Y.XmlText) {
    for (const op of node.toDelta() as DeltaOp[]) {
      if (typeof op.insert !== "string") {
        into.rich = true;
        continue;
      }
      if (op.attributes !== undefined && Object.keys(op.attributes).length > 0) into.rich = true;
      into.text += op.insert;
    }
    return;
  }
  for (const child of node.toArray()) {
    if (child instanceof Y.XmlText) readInline(child, into);
    else if (isElement(child)) {
      if (child.nodeName === CONTAINER || child.nodeName === GROUP) continue;
      if (child.nodeName === HARD_BREAK) into.text += "\n";
      else {
        into.rich = true;
        readInline(child, into);
      }
    }
  }
}

/** Plain text of a content node: hard breaks become "\n". */
export function plainText(content: Y.XmlElement | null): string {
  if (content === null) return "";
  const summary: InlineSummary = { text: "", rich: false };
  readInline(content, summary);
  return sanitize(summary.text);
}

function inlineCanonical(node: Y.XmlElement | Y.XmlText): unknown[] {
  const out: unknown[] = [];
  if (node instanceof Y.XmlText) {
    for (const op of node.toDelta() as DeltaOp[]) {
      out.push({
        t: typeof op.insert === "string" ? sanitize(op.insert) : cleanJson(op.insert),
        ...(op.attributes !== undefined && Object.keys(op.attributes).length > 0
          ? { a: cleanJson(op.attributes) }
          : {}),
      });
    }
    return out;
  }
  for (const child of node.toArray()) {
    if (child instanceof Y.XmlText) out.push(...inlineCanonical(child));
    else if (isElement(child) && child.nodeName !== CONTAINER && child.nodeName !== GROUP) {
      out.push({
        n: child.nodeName,
        a: cleanJson(child.getAttributes()),
        c: inlineCanonical(child),
      });
    }
  }
  return out;
}

const sha256hex = (value: string): string =>
  createHash("sha256").update(value, "utf8").digest("hex");

/** Fingerprint of the content node alone (type, props without defaults, inline content). */
export function contentFingerprint(content: Y.XmlElement | null): string {
  if (content === null) return sha256hex("null");
  return sha256hex(
    canonicalJson({
      type: content.nodeName,
      props: cleanProps(content.getAttributes()),
      inline: inlineCanonical(content),
    }),
  );
}

/** Merkle-style fingerprint of a block subtree: own content plus the child fingerprints. */
export function blockFingerprint(ref: BlockRef): string {
  return sha256hex(
    canonicalJson({
      content: contentFingerprint(ref.content),
      children: ref.children.map(blockFingerprint),
    }),
  );
}

// --- snapshot -------------------------------------------------------------------------------

export interface SnapshotBlock {
  block_id: string;
  type: string;
  text: string;
  props: Record<string, unknown>;
  depth: number;
  parent_block_id: string | null;
  fingerprint: string;
  rich: boolean;
}

export function snapshotBlocks(doc: Y.Doc): SnapshotBlock[] {
  const index = indexDocument(doc);
  const names = new Map<BlockRef, string>();
  const used = new Set<string>();
  let anonymous = 0;
  for (const ref of index.all) {
    let name = ref.id ?? `missing-${String(++anonymous)}`;
    if (used.has(name)) {
      let n = 2;
      while (used.has(`${name}~${String(n)}`)) n += 1;
      name = `${name}~${String(n)}`;
    }
    used.add(name);
    names.set(ref, name);
  }
  return index.all.map((ref) => {
    const summary: InlineSummary = { text: "", rich: false };
    if (ref.content !== null) readInline(ref.content, summary);
    const type = ref.content?.nodeName ?? "unknown";
    const fullText = sanitize(summary.text);
    const tooLong = fullText.length > MAX_TEXT;
    return {
      block_id: names.get(ref) ?? "",
      type,
      text: tooLong ? Array.from(fullText).slice(0, MAX_TEXT).join("") : fullText,
      props: ref.content === null ? {} : cleanProps(ref.content.getAttributes()),
      depth: ref.depth,
      parent_block_id: ref.parent === null ? null : (names.get(ref.parent) ?? null),
      fingerprint: blockFingerprint(ref),
      rich: summary.rich || tooLong || !SIMPLE_TYPES.has(type),
    };
  });
}

/** Ids of the block and all its descendants. */
export function subtreeIds(ref: BlockRef): string[] {
  const ids: string[] = [];
  const walk = (r: BlockRef): void => {
    if (r.id !== null) ids.push(r.id);
    r.children.forEach(walk);
  };
  walk(ref);
  return ids;
}
