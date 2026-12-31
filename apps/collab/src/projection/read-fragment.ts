import * as Y from "yjs";
import type { BlockLink } from "./types.js";
import { cleanJson, normalizeText, sanitize } from "./text.js";

/** A block as stored in the Yjs fragment, before ids, paths and hashes are derived. */
export interface RawBlock {
  /** `blockContainer` attribute `id`; null when missing or not a string. */
  id: string | null;
  type: string;
  props: Record<string, unknown>;
  text: string;
  links: BlockLink[];
  marks: string[];
  children: RawBlock[];
}

/*
 * Layout written by BlockNote 0.58 (see docs/architecture/block-projection.md):
 *
 *   XmlFragment "document-store"
 *     blockGroup
 *       blockContainer {id}
 *         <content node>  paragraph | heading | table | codeBlock | image | ...  (props = attributes)
 *           XmlText (deltas: marks as attributes, link as {href}) | hardBreak | tableRow > tableCell > tableParagraph > XmlText
 *         blockGroup (optional, nested children)
 */

const GROUP = "blockGroup";
const CONTAINER = "blockContainer";
const HARD_BREAK = "hardBreak";

interface Inline {
  text: string;
  links: BlockLink[];
  marks: Set<string>;
}

function isElement(node: unknown): node is Y.XmlElement {
  return node instanceof Y.XmlElement;
}

function readInline(node: Y.XmlElement | Y.XmlFragment | Y.XmlText, into: Inline): void {
  if (node instanceof Y.XmlText) {
    let openHref: string | null = null;
    for (const op of node.toDelta() as {
      insert?: unknown;
      attributes?: Record<string, unknown>;
    }[]) {
      if (typeof op.insert !== "string") continue;
      const attrs = op.attributes ?? {};
      for (const name of Object.keys(attrs)) if (name !== "link") into.marks.add(name);
      const link = attrs["link"];
      const href =
        link !== null && typeof link === "object" && "href" in link && typeof link.href === "string"
          ? sanitize(link.href)
          : null;
      if (href !== null) {
        const last = into.links[into.links.length - 1];
        if (openHref === href && last !== undefined) last.text += op.insert;
        else into.links.push({ href, text: op.insert });
      }
      openHref = href;
      into.text += op.insert;
    }
    return;
  }
  for (const child of node.toArray()) {
    if (child instanceof Y.XmlText) readInline(child, into);
    else if (isElement(child)) {
      if (child.nodeName === CONTAINER) continue; // nested blocks are read as children
      if (child.nodeName === HARD_BREAK) into.text += "\n";
      else readInline(child, into);
    }
  }
}

function inlineOf(node: Y.XmlElement | Y.XmlText): Inline {
  const inline: Inline = { text: "", links: [], marks: new Set() };
  readInline(node, inline);
  inline.links = inline.links
    .map((l) => ({ href: l.href, text: normalizeText(l.text) }))
    .filter((l) => l.href !== "");
  return inline;
}

function tableText(table: Y.XmlElement): string | null {
  const rows: string[] = [];
  let found = false;
  for (const row of table.toArray()) {
    if (!isElement(row) || row.nodeName !== "tableRow") continue;
    found = true;
    const cells: string[] = [];
    for (const cell of row.toArray()) {
      if (isElement(cell)) cells.push(normalizeText(inlineOf(cell).text));
    }
    if (cells.some((c) => c !== "")) rows.push(cells.join(" | "));
  }
  return found ? rows.join("\n") : null;
}

/** Container blocks that live inside a content node (e.g. columns). */
function embeddedContainers(node: Y.XmlElement): Y.XmlElement[] {
  const found: Y.XmlElement[] = [];
  for (const child of node.toArray()) {
    if (!isElement(child)) continue;
    if (child.nodeName === CONTAINER) found.push(child);
    else found.push(...embeddedContainers(child));
  }
  return found;
}

function readContent(
  node: Y.XmlElement | Y.XmlText,
  type: string,
): Omit<RawBlock, "id" | "children"> {
  const inline = inlineOf(node);
  const table = type === "table" && isElement(node) ? tableText(node) : null;
  return {
    type,
    props: isElement(node) ? (cleanJson(node.getAttributes()) as Record<string, unknown>) : {},
    text: table ?? normalizeText(inline.text),
    links: inline.links,
    marks: [...inline.marks].map(sanitize),
  };
}

function readContainer(container: Y.XmlElement): RawBlock {
  const rawId: unknown = container.getAttribute("id");
  const id = typeof rawId === "string" && rawId !== "" ? sanitize(rawId) : null;
  const nodes = container.toArray();
  const content = nodes.find(
    (n): n is Y.XmlElement => isElement(n) && n.nodeName !== GROUP && n.nodeName !== CONTAINER,
  );
  const block: RawBlock = {
    id,
    ...(content === undefined
      ? { type: "unknown", props: {}, text: "", links: [], marks: [] }
      : readContent(content, content.nodeName)),
    children: [],
  };
  for (const node of nodes) {
    if (isElement(node) && node.nodeName === GROUP) block.children.push(...readList(node));
    else if (isElement(node) && node.nodeName === CONTAINER)
      block.children.push(readContainer(node));
  }
  if (content !== undefined) {
    for (const nested of embeddedContainers(content)) block.children.push(readContainer(nested));
  }
  return block;
}

function readList(parent: Y.XmlElement | Y.XmlFragment): RawBlock[] {
  const blocks: RawBlock[] = [];
  for (const node of parent.toArray()) {
    if (node instanceof Y.XmlText) {
      const content = readContent(node, "text");
      if (content.text !== "") blocks.push({ id: null, ...content, children: [] });
    } else if (isElement(node)) {
      if (node.nodeName === GROUP) blocks.push(...readList(node));
      else if (node.nodeName === CONTAINER) blocks.push(readContainer(node));
      else {
        // Not a block container: project generically instead of dropping it.
        blocks.push({ id: null, ...readContent(node, node.nodeName), children: [] });
      }
    }
  }
  return blocks;
}

/** Reads the BlockNote block tree from the `document-store` fragment, using only Yjs. */
export function readFragment(fragment: Y.XmlFragment): RawBlock[] {
  return readList(fragment);
}
