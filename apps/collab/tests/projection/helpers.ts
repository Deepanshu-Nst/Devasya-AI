import { readFileSync, readdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import * as Y from "yjs";
import { projectDocument } from "../../src/projection/project.js";
import type { ProjectedBlock } from "../../src/projection/types.js";

export const FIXTURE_DIR = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../fixtures/blocknote",
);
export const PAGE_ID = "11111111-2222-4333-8444-555555555555";

export function fixtureNames(): string[] {
  return readdirSync(FIXTURE_DIR)
    .filter((f) => f.endsWith(".ydoc.bin"))
    .map((f) => f.replace(".ydoc.bin", ""))
    .sort();
}

export function fixtureState(name: string): Uint8Array {
  return new Uint8Array(readFileSync(resolve(FIXTURE_DIR, `${name}.ydoc.bin`)));
}

/** BlockNote's own reading of the fixture (`editor.document`). */
export function fixtureBlocks(name: string): EditorBlock[] {
  return JSON.parse(
    readFileSync(resolve(FIXTURE_DIR, `${name}.blocks.json`), "utf8"),
  ) as EditorBlock[];
}

export interface EditorBlock {
  id: string;
  type: string;
  props: Record<string, unknown>;
  content?: unknown;
  children: EditorBlock[];
}

export function docFrom(state: Uint8Array): Y.Doc {
  const doc = new Y.Doc();
  Y.applyUpdate(doc, state);
  return doc;
}

export function project(state: Uint8Array, pageId: string = PAGE_ID): ProjectedBlock[] {
  return projectDocument(docFrom(state), pageId);
}

// --- independent reading of BlockNote's JSON, used as the expected value ---

const collapse = (s: string): string => s.normalize("NFKC").replace(/\s+/g, " ").trim();

interface Inline {
  type: string;
  text?: string;
  content?: Inline[];
  styles?: Record<string, unknown>;
}

function inlineText(content: Inline[]): string {
  return content
    .map((c) => (c.type === "link" ? inlineText(c.content ?? []) : (c.text ?? "")))
    .join("");
}

export function expectedText(block: EditorBlock): string {
  const content = block.content as
    { type?: string; rows?: { cells: { content: Inline[] }[] }[] } | Inline[] | undefined;
  if (content === undefined) return "";
  if (Array.isArray(content)) return collapse(inlineText(content));
  if (content.type === "tableContent") {
    return (content.rows ?? [])
      .map((r) => r.cells.map((c) => collapse(inlineText(c.content))).join(" | "))
      .join("\n");
  }
  return "";
}

export interface ExpectedRow {
  sourceBlockId: string;
  blockType: string;
  parentSourceBlockId: string | null;
  depth: number;
  position: number;
  ordinal: number;
  text: string;
}

export function flatten(blocks: EditorBlock[]): ExpectedRow[] {
  const rows: ExpectedRow[] = [];
  const walk = (list: EditorBlock[], parent: string | null, depth: number): void => {
    list.forEach((b, position) => {
      rows.push({
        sourceBlockId: b.id,
        blockType: b.type,
        parentSourceBlockId: parent,
        depth,
        position,
        ordinal: rows.length,
        text: expectedText(b),
      });
      walk(b.children, b.id, depth + 1);
    });
  };
  walk(blocks, null, 0);
  return rows;
}

export function asRow(b: ProjectedBlock): ExpectedRow {
  return {
    sourceBlockId: b.sourceBlockId,
    blockType: b.blockType,
    parentSourceBlockId: b.parentSourceBlockId,
    depth: b.depth,
    position: b.position,
    ordinal: b.ordinal,
    text: b.text,
  };
}
