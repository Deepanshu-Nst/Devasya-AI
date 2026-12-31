/**
 * A deliberately small Markdown subset for model answers: headings, paragraphs, bullet and
 * numbered lists (nested by indentation), block quotes, fenced code, GFM tables, horizontal
 * rules, bold, italic, inline code, http(s) links, `[S1]` source and `[W1]` web citation
 * markers. Raw HTML is never interpreted: it stays literal text, except `<br>` inside a
 * table cell, which models use for line breaks there and which becomes a line break node.
 * The output is a plain AST that React renders without innerHTML.
 */
export type Inline =
  | { type: "text"; text: string }
  | { type: "code"; text: string }
  | { type: "strong"; children: Inline[] }
  | { type: "em"; children: Inline[] }
  | { type: "link"; href: string; children: Inline[] }
  | { type: "cite"; refs: string[] }
  | { type: "break" };

export interface ListItem {
  inline: Inline[];
  children: ListNode[];
}
export interface ListNode {
  type: "list";
  ordered: boolean;
  items: ListItem[];
}
export type Block =
  | { type: "heading"; level: number; inline: Inline[] }
  | { type: "paragraph"; inline: Inline[] }
  | { type: "code"; lang: string; text: string }
  | { type: "quote"; blocks: Block[] }
  | { type: "table"; header: Inline[][]; rows: Inline[][][] }
  | { type: "rule" }
  | ListNode;

/** `[S1]` workspace sources and `[W1]` web sources, alone or in a list (`[S1, W2]`). */
const CITE = /^\[\s*([SW]\d{1,4}(?:\s*[,;]\s*[SW]\d{1,4})*)\s*\]/;
const LINK = /^\[([^\]\n]+)\]\(([^)\s]+)\)/;

/** Only absolute http/https URLs are linkable. Everything else renders as text. */
export function safeHref(raw: string): string | null {
  try {
    const url = new URL(raw);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}

function pushText(out: Inline[], text: string): void {
  if (!text) return;
  const last = out[out.length - 1];
  if (last?.type === "text") last.text += text;
  else out.push({ type: "text", text });
}

function isWordChar(ch: string | undefined): boolean {
  return ch !== undefined && /[\p{L}\p{N}]/u.test(ch);
}

export function parseInline(src: string): Inline[] {
  const out: Inline[] = [];
  let i = 0;
  while (i < src.length) {
    const ch = src[i]!;
    if (ch === "`") {
      const end = src.indexOf("`", i + 1);
      if (end > i + 1) {
        out.push({ type: "code", text: src.slice(i + 1, end) });
        i = end + 1;
        continue;
      }
    } else if (ch === "*" && src.startsWith("**", i)) {
      const end = src.indexOf("**", i + 2);
      if (end > i + 2) {
        out.push({ type: "strong", children: parseInline(src.slice(i + 2, end)) });
        i = end + 2;
        continue;
      }
    } else if ((ch === "*" || ch === "_") && !(ch === "_" && isWordChar(src[i - 1]))) {
      const end = src.indexOf(ch, i + 1);
      const inner = end > i + 1 ? src.slice(i + 1, end) : "";
      const closes = ch === "*" || !isWordChar(src[end + 1]);
      if (inner && closes && !/^\s|\s$/.test(inner)) {
        out.push({ type: "em", children: parseInline(inner) });
        i = end + 1;
        continue;
      }
    } else if (ch === "[") {
      const rest = src.slice(i);
      const cite = CITE.exec(rest);
      if (cite) {
        out.push({ type: "cite", refs: cite[1]!.split(/\s*[,;]\s*/) });
        i += cite[0].length;
        continue;
      }
      const link = LINK.exec(rest);
      if (link) {
        const href = safeHref(link[2]!);
        if (href) out.push({ type: "link", href, children: parseInline(link[1]!) });
        else pushText(out, link[1]!);
        i += link[0].length;
        continue;
      }
    }
    pushText(out, ch);
    i += 1;
  }
  return out;
}

const FENCE = /^\s{0,3}```\s*([\w+-]*)\s*$/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const LIST_LINE = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
const QUOTE = /^\s{0,3}>\s?(.*)$/;
const RULE = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const TABLE_DELIMITER = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
const CELL_BREAK = /<br\s*\/?>/i;

/** Cells of one table row; pipes escaped as `\|` stay in the cell. */
function splitRow(line: string): string[] {
  let body = line.trim();
  if (body.startsWith("|")) body = body.slice(1);
  if (body.endsWith("|") && !body.endsWith("\\|")) body = body.slice(0, -1);
  return body.split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, "|"));
}

function parseCell(src: string): Inline[] {
  const out: Inline[] = [];
  src.split(CELL_BREAK).forEach((part, index) => {
    if (index > 0) out.push({ type: "break" });
    out.push(...parseInline(part.trim()));
  });
  return out;
}

function isTableStart(lines: string[], i: number): boolean {
  const next = lines[i + 1];
  return (
    lines[i]!.includes("|") &&
    next !== undefined &&
    next.includes("-") &&
    (next.includes("|") || lines[i]!.trim().startsWith("|")) &&
    TABLE_DELIMITER.test(next)
  );
}

function indentOf(spaces: string): number {
  return spaces.replace(/\t/g, "    ").length;
}

function parseList(lines: string[], start: number): { node: ListNode; next: number } {
  const first = LIST_LINE.exec(lines[start]!)!;
  const baseIndent = indentOf(first[1]!);
  const ordered = /\d/.test(first[2]!);
  const node: ListNode = { type: "list", ordered, items: [] };
  let i = start;
  while (i < lines.length) {
    const match = LIST_LINE.exec(lines[i]!);
    if (match) {
      const indent = indentOf(match[1]!);
      if (indent < baseIndent) break;
      if (indent > baseIndent) {
        const last = node.items[node.items.length - 1];
        if (!last) break;
        const nested = parseList(lines, i);
        last.children.push(nested.node);
        i = nested.next;
        continue;
      }
      if (/\d/.test(match[2]!) !== ordered) break;
      node.items.push({ inline: parseInline(match[3]!), children: [] });
      i += 1;
      continue;
    }
    const line = lines[i]!;
    // Lazy continuation of the previous item: an indented, non-block line.
    if (line.trim() && /^\s+/.test(line) && !FENCE.test(line) && node.items.length > 0) {
      const last = node.items[node.items.length - 1]!;
      last.inline = parseInline(`${inlineSource(last.inline)} ${line.trim()}`);
      i += 1;
      continue;
    }
    break;
  }
  return { node, next: i };
}

// Re-serialising is only needed for lazy continuations; keep it approximate but lossless
// enough for the subset (markers are re-emitted).
function inlineSource(nodes: Inline[]): string {
  return nodes
    .map((n): string => {
      switch (n.type) {
        case "text":
          return n.text;
        case "code":
          return `\`${n.text}\``;
        case "strong":
          return `**${inlineSource(n.children)}**`;
        case "em":
          return `*${inlineSource(n.children)}*`;
        case "link":
          return `[${inlineSource(n.children)}](${n.href})`;
        case "cite":
          return `[${n.refs.join(", ")}]`;
        case "break":
          return "<br>";
      }
    })
    .join("");
}

export function parseMarkdown(src: string): Block[] {
  const lines = src.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let paragraph: string[] = [];
  const flush = () => {
    if (paragraph.length > 0) {
      blocks.push({ type: "paragraph", inline: parseInline(paragraph.join(" ")) });
      paragraph = [];
    }
  };
  let i = 0;
  while (i < lines.length) {
    const line = lines[i]!;
    const fence = FENCE.exec(line);
    if (fence) {
      flush();
      const body: string[] = [];
      i += 1;
      while (i < lines.length && !FENCE.test(lines[i]!)) {
        body.push(lines[i]!);
        i += 1;
      }
      i += 1; // closing fence (or end of input while streaming)
      blocks.push({ type: "code", lang: fence[1]!, text: body.join("\n") });
      continue;
    }
    if (!line.trim()) {
      flush();
      i += 1;
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      flush();
      blocks.push({ type: "heading", level: heading[1]!.length, inline: parseInline(heading[2]!) });
      i += 1;
      continue;
    }
    if (RULE.test(line)) {
      flush();
      blocks.push({ type: "rule" });
      i += 1;
      continue;
    }
    if (isTableStart(lines, i)) {
      flush();
      const header = splitRow(line);
      const width = header.length;
      const rows: Inline[][][] = [];
      i += 2;
      while (i < lines.length && lines[i]!.trim() && lines[i]!.includes("|")) {
        const cells = splitRow(lines[i]!);
        // GFM: extra cells are dropped, missing ones are empty.
        rows.push(Array.from({ length: width }, (_, c) => parseCell(cells[c] ?? "")));
        i += 1;
      }
      blocks.push({ type: "table", header: header.map(parseCell), rows });
      continue;
    }
    if (LIST_LINE.test(line)) {
      flush();
      const { node, next } = parseList(lines, i);
      blocks.push(node);
      i = next;
      continue;
    }
    if (QUOTE.test(line)) {
      flush();
      const body: string[] = [];
      while (i < lines.length && QUOTE.test(lines[i]!)) {
        body.push(QUOTE.exec(lines[i]!)![1]!);
        i += 1;
      }
      blocks.push({ type: "quote", blocks: parseMarkdown(body.join("\n")) });
      continue;
    }
    paragraph.push(line.trim());
    i += 1;
  }
  flush();
  return blocks;
}
