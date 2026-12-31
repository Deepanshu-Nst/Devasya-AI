import { parseMarkdown, type Block, type Inline } from "./markdown";

/**
 * Artifacts: parts of an answer worth opening beside the chat in the canvas. A long code
 * block becomes a code artifact; a long structured answer (several headings, plenty of
 * text) becomes a document artifact. Everything here is client-side and per session.
 */
export interface Artifact {
  /** Stable within a session: `<message id>:<kind>:<index>`. */
  id: string;
  kind: "code" | "document";
  title: string;
  /** Code language as written after the fence ("" when none); "markdown" for documents. */
  language: string;
  /** File extension used for Download, without the dot. */
  extension: string;
  content: string;
}

export const MIN_CODE_LINES = 15;
export const MIN_DOCUMENT_HEADINGS = 2;
export const MIN_DOCUMENT_CHARS = 1200;

const EXTENSIONS: Record<string, string> = {
  python: "py",
  py: "py",
  typescript: "ts",
  ts: "ts",
  tsx: "tsx",
  javascript: "js",
  js: "js",
  jsx: "jsx",
  json: "json",
  bash: "sh",
  sh: "sh",
  shell: "sh",
  zsh: "sh",
  html: "html",
  css: "css",
  scss: "scss",
  sql: "sql",
  go: "go",
  golang: "go",
  rust: "rs",
  rs: "rs",
  java: "java",
  kotlin: "kt",
  kt: "kt",
  swift: "swift",
  c: "c",
  cpp: "cpp",
  "c++": "cpp",
  csharp: "cs",
  cs: "cs",
  ruby: "rb",
  rb: "rb",
  php: "php",
  yaml: "yml",
  yml: "yml",
  toml: "toml",
  xml: "xml",
  markdown: "md",
  md: "md",
  r: "r",
  dockerfile: "dockerfile",
};

const LANGUAGE_NAMES: Record<string, string> = {
  py: "Python",
  ts: "TypeScript",
  tsx: "TypeScript",
  js: "JavaScript",
  jsx: "JavaScript",
  json: "JSON",
  sh: "Shell",
  html: "HTML",
  css: "CSS",
  scss: "SCSS",
  sql: "SQL",
  go: "Go",
  rs: "Rust",
  java: "Java",
  kt: "Kotlin",
  swift: "Swift",
  c: "C",
  cpp: "C++",
  cs: "C#",
  rb: "Ruby",
  php: "PHP",
  yml: "YAML",
  toml: "TOML",
  xml: "XML",
  md: "Markdown",
  r: "R",
  dockerfile: "Dockerfile",
};

/** Download extension for a fenced code language; "txt" when unknown. */
export function extensionFor(language: string): string {
  return EXTENSIONS[language.trim().toLowerCase()] ?? "txt";
}

const CITE_MARKER = /\s?\[\s*[SW]\d{1,4}(?:\s*[,;]\s*[SW]\d{1,4})*\s*\]/g;

/** Source markers mean nothing outside the answer; artifacts drop them. */
export function withoutCitations(text: string): string {
  return text.replace(CITE_MARKER, "");
}

function plain(nodes: Inline[]): string {
  return nodes
    .map((node): string => {
      switch (node.type) {
        case "text":
        case "code":
          return node.text;
        case "strong":
        case "em":
        case "link":
          return plain(node.children);
        case "cite":
          return "";
        case "break":
          return " ";
      }
    })
    .join("")
    .trim();
}

function lineCount(text: string): number {
  return text.replace(/\n+$/, "").split("\n").length;
}

/** The artifacts in one answer, in reading order (the document first, if any). */
export function detectArtifacts(messageId: string, content: string): Artifact[] {
  if (!content.trim()) return [];
  const blocks: Block[] = parseMarkdown(content);
  const out: Artifact[] = [];
  const headings = blocks.filter((b) => b.type === "heading");
  if (headings.length >= MIN_DOCUMENT_HEADINGS && content.trim().length >= MIN_DOCUMENT_CHARS) {
    const first = headings[0]!;
    const title = (first.type === "heading" ? plain(first.inline) : "") || "Document";
    out.push({
      id: `${messageId}:document:0`,
      kind: "document",
      title,
      language: "markdown",
      extension: "md",
      content: withoutCitations(content).trim(),
    });
  }
  let index = 0;
  for (const block of blocks) {
    if (block.type !== "code") continue;
    if (lineCount(block.text) >= MIN_CODE_LINES) {
      const extension = extensionFor(block.lang);
      const name = LANGUAGE_NAMES[extension] ?? "Code";
      out.push({
        id: `${messageId}:code:${index}`,
        kind: "code",
        title: `${name} code`,
        language: block.lang,
        extension,
        content: block.text,
      });
    }
    index += 1;
  }
  return out;
}

/** "launch-plan.md": a file-system friendly name from the title. */
export function downloadName(artifact: Pick<Artifact, "title" | "extension">): string {
  const base =
    artifact.title
      .toLowerCase()
      .normalize("NFKD")
      .replace(/[^\p{L}\p{N}]+/gu, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 60) || "artifact";
  return `${base}.${artifact.extension}`;
}

export interface ArtifactVersion {
  /** 1 is the original from the answer; 2+ are saved edits. */
  number: number;
  content: string;
}

export interface ArtifactHistory {
  versions: ArtifactVersion[];
  /** Index into `versions` of the version on screen. */
  current: number;
}

export function createHistory(content: string): ArtifactHistory {
  return { versions: [{ number: 1, content }], current: 0 };
}

/** Saves an edit as the next version; saving unchanged text keeps the history as is. */
export function saveVersion(history: ArtifactHistory, content: string): ArtifactHistory {
  const latest = history.versions[history.versions.length - 1]!;
  if (content === latest.content) {
    return { ...history, current: history.versions.length - 1 };
  }
  const versions = [...history.versions, { number: latest.number + 1, content }];
  return { versions, current: versions.length - 1 };
}

export function selectVersion(history: ArtifactHistory, index: number): ArtifactHistory {
  if (index < 0 || index >= history.versions.length) return history;
  return { ...history, current: index };
}

export function currentVersion(history: ArtifactHistory): ArtifactVersion {
  return history.versions[history.current]!;
}

/** Room left in a question for the quoted artifact, leaving space for the user's words. */
export const QUOTE_BUDGET_CHARS = 1200;

/** Each line as Markdown quote; long text is cut at `max` characters. */
export function quoteText(text: string, max = QUOTE_BUDGET_CHARS): string {
  const trimmed = text.trim();
  const cut = trimmed.length > max ? `${trimmed.slice(0, max).trimEnd()}…` : trimmed;
  return cut
    .split("\n")
    .map((line) => (line.trim() ? `> ${line}` : ">"))
    .join("\n");
}

/** What "Ask about my edits" puts in the composer: a short reference and the edited text. */
export function editReference(
  artifact: Pick<Artifact, "title" | "kind" | "language">,
  version: ArtifactVersion,
): string {
  const quoted =
    artifact.kind === "code"
      ? quoteText(`\`\`\`${artifact.language}\n${version.content.trim()}\n\`\`\``)
      : quoteText(version.content);
  return `About my edited version (v${version.number}) of "${artifact.title}":\n\n${quoted}\n\n`;
}
