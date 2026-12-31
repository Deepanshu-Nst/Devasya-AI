/** One `blocks` row derived from the BlockNote document (contract section 4). */
export interface ProjectedBlock {
  /** UUIDv5 of `{pageId}:{sourceBlockId}`. */
  id: string;
  /** BlockNote block id, made unique within the document (`~n` suffix for duplicates). */
  sourceBlockId: string;
  blockType: string;
  parentId: string | null;
  parentSourceBlockId: string | null;
  /** Index among siblings. */
  position: number;
  /** Depth-first pre-order index over the whole document. */
  ordinal: number;
  depth: number;
  text: string;
  headingPath: string[];
  headingContext: string;
  properties: BlockProperties;
  /** sha256 (32 bytes) of the canonical JSON of the content-defining fields. */
  contentHash: Buffer;
}

export interface BlockLink {
  href: string;
  text: string;
}

export interface BlockProperties {
  props: Record<string, unknown>;
  links: BlockLink[];
  marks: string[];
}

export const MAX_TEXT_LENGTH = 20000;
export const MAX_HEADING_LENGTH = 200;
export const MAX_HEADING_DEPTH = 16;
export const MAX_DEPTH = 64;
export const MAX_SOURCE_ID_LENGTH = 128;
