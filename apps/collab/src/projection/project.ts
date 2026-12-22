import * as Y from "yjs";
import { readFragment, type RawBlock } from "./read-fragment.js";
import { canonicalJson, sha256, truncate } from "./text.js";
import {
  MAX_DEPTH,
  MAX_HEADING_DEPTH,
  MAX_HEADING_LENGTH,
  MAX_TEXT_LENGTH,
  type BlockProperties,
  type ProjectedBlock,
} from "./types.js";
import { uuidV5 } from "./uuid.js";

/** The Yjs fragment BlockNote writes to (apps/web `FRAGMENT_NAME`). */
export const DOCUMENT_FRAGMENT = "document-store";

/** BlockNote props that equal the schema default carry no information and are dropped. */
const DEFAULT_PROPS: Record<string, unknown> = {
  backgroundColor: "default",
  textColor: "default",
  textAlignment: "left",
  isToggleable: false,
  name: "",
  caption: "",
  colspan: 1,
  rowspan: 1,
  checked: false,
};

const BLOCK_TYPE = /^[a-zA-Z][a-zA-Z0-9_-]{0,63}$/;

function cleanProps(props: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(props)) {
    if (key in DEFAULT_PROPS && DEFAULT_PROPS[key] === value) continue;
    out[key] = value;
  }
  return out;
}

/** Assigns unique source ids: the first holder keeps an id, later ones get `~n`. */
class SourceIds {
  private readonly seen = new Set<string>();
  private readonly counts = new Map<string, number>();
  private anonymous = 0;

  constructor(private readonly reserved: ReadonlySet<string>) {}

  next(raw: string | null): string {
    let base = raw;
    if (base === null) base = `missing-${String(++this.anonymous)}`;
    else if (base.length > 120) base = `h-${sha256(base).toString("hex")}`;
    if (!this.seen.has(base)) {
      this.seen.add(base);
      return base;
    }
    let n = this.counts.get(base) ?? 1;
    let candidate: string;
    do {
      n += 1;
      candidate = `${base}~${String(n)}`;
    } while (this.seen.has(candidate) || this.reserved.has(candidate));
    this.counts.set(base, n);
    this.seen.add(candidate);
    return candidate;
  }
}

function collectRawIds(blocks: RawBlock[], into: Set<string>): void {
  for (const b of blocks) {
    if (b.id !== null) into.add(b.id);
    collectRawIds(b.children, into);
  }
}

interface Heading {
  level: number;
  text: string;
}

function headingLevel(block: RawBlock): number {
  const level = Number(block.props["level"]);
  return Number.isInteger(level) && level >= 1 ? level : 1;
}

/**
 * Pure projection of the BlockNote document in `doc` into `blocks` rows. The result depends
 * only on the logical content of the document, not on how its updates were encoded.
 */
export function projectDocument(doc: Y.Doc, pageId: string): ProjectedBlock[] {
  const roots = readFragment(doc.getXmlFragment(DOCUMENT_FRAGMENT));
  const rawIds = new Set<string>();
  collectRawIds(roots, rawIds);
  const ids = new SourceIds(rawIds);
  const out: ProjectedBlock[] = [];

  const walk = (
    blocks: RawBlock[],
    parent: ProjectedBlock | null,
    depth: number,
    inherited: Heading[],
  ): void => {
    // Headings only scope their own sibling list (and its descendants).
    let headings = inherited;
    blocks.forEach((raw, position) => {
      const sourceBlockId = ids.next(raw.id);
      const text = truncate(raw.text, MAX_TEXT_LENGTH);
      // A heading first closes the sections of the same or lower rank, then reads its path.
      const isHeading = raw.type === "heading" && text !== "";
      const level = isHeading ? headingLevel(raw) : 0;
      if (isHeading) headings = headings.filter((h) => h.level < level);
      const headingPath = headings
        .slice(-MAX_HEADING_DEPTH)
        .map((h) => truncate(h.text, MAX_HEADING_LENGTH));
      const headingContext = headingPath.join(" / ");
      const properties: BlockProperties = {
        props: cleanProps(raw.props),
        links: raw.links,
        marks: [...raw.marks].sort(),
      };
      const blockType = BLOCK_TYPE.test(raw.type) ? raw.type : "unknown";
      const block: ProjectedBlock = {
        id: uuidV5(`${pageId}:${sourceBlockId}`),
        sourceBlockId,
        blockType,
        parentId: parent?.id ?? null,
        parentSourceBlockId: parent?.sourceBlockId ?? null,
        position,
        ordinal: out.length,
        depth: Math.min(depth, MAX_DEPTH),
        text,
        headingPath,
        headingContext,
        properties,
        contentHash: sha256(
          canonicalJson([
            blockType,
            text,
            headingContext,
            properties,
            parent?.sourceBlockId ?? null,
            position,
          ]),
        ),
      };
      out.push(block);
      // A heading opens a section for the blocks after it and for its own children.
      if (isHeading) headings = [...headings, { level, text }];
      walk(raw.children, block, depth + 1, headings);
    });
  };
  walk(roots, null, 0, []);
  return out;
}
