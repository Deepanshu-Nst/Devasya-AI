"use client";

import { Check, Copy } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";

import type { Citation, WebSource } from "@/lib/api/ask-schemas";
import { cn } from "@devasya/ui/lib/utils";

import { CitationChip } from "./citation-chip";
import { parseMarkdown, type Block, type Inline, type ListNode } from "./markdown";
import { WebCitationChip } from "./web-sources";

interface Context {
  /** Validated citations from the final message. Empty while streaming. */
  citations: ReadonlyMap<string, Citation>;
  /** Web sources behind `[W1]` markers. Empty while streaming. */
  webSources: ReadonlyMap<string, WebSource>;
  conversationId: string | null;
}

const NO_WEB_SOURCES: ReadonlyMap<string, WebSource> = new Map();

function renderInline(nodes: Inline[], ctx: Context): ReactNode[] {
  return nodes.map((node, index) => {
    switch (node.type) {
      case "text":
        return node.text;
      case "break":
        return <br key={index} />;
      case "code":
        return (
          <code
            key={index}
            className="bg-muted text-foreground rounded-[5px] px-1.5 py-0.5 font-mono text-[0.84em]"
          >
            {node.text}
          </code>
        );
      case "strong":
        return (
          <strong key={index} className="text-foreground font-semibold">
            {renderInline(node.children, ctx)}
          </strong>
        );
      case "em":
        return <em key={index}>{renderInline(node.children, ctx)}</em>;
      case "link":
        return (
          <a
            key={index}
            href={node.href}
            target="_blank"
            rel="noopener noreferrer nofollow"
            className="text-foreground decoration-foreground/30 hover:decoration-foreground underline underline-offset-[3px] transition-colors"
          >
            {renderInline(node.children, ctx)}
          </a>
        );
      case "cite":
        // Markers become links only when the final message validated them. While the answer
        // streams (or if a label is unknown) they stay inert text.
        return (
          <span key={index}>
            {node.refs.map((ref) => {
              const web = ref.startsWith("W") ? ctx.webSources.get(ref) : undefined;
              if (web) return <WebCitationChip key={ref} source={web} />;
              const citation = ctx.citations.get(ref);
              return citation ? (
                <CitationChip key={ref} citation={citation} conversationId={ctx.conversationId} />
              ) : (
                <span key={ref} className="text-muted-foreground mx-0.5 font-sans text-xs">
                  [{ref}]
                </span>
              );
            })}
          </span>
        );
    }
  });
}

function renderList(list: ListNode, ctx: Context, key: number, nested = false): ReactNode {
  const Tag = list.ordered ? "ol" : "ul";
  return (
    <Tag
      key={key}
      className={cn(
        list.ordered ? "list-decimal" : "list-disc",
        "marker:text-muted-foreground flex flex-col gap-1.5 pl-6",
        nested && "mt-1.5",
      )}
    >
      {list.items.map((item, index) => (
        <li key={index} className="pl-1">
          {renderInline(item.inline, ctx)}
          {item.children.map((child, childIndex) => renderList(child, ctx, childIndex, true))}
        </li>
      ))}
    </Tag>
  );
}

/** Answer headings: a calm scale inside the reading text, with air above. */
const HEADING_CLASS: Record<number, string> = {
  1: "mt-4 text-[1.3em] leading-snug font-semibold tracking-tight first:mt-0",
  2: "mt-3 text-[1.15em] leading-snug font-semibold tracking-tight first:mt-0",
  3: "mt-2 text-[1.05em] font-semibold first:mt-0",
  4: "mt-1 font-semibold first:mt-0",
  5: "font-medium",
  6: "text-muted-foreground font-medium",
};

const COPIED_MS = 1600;

function CodeBlock({ lang, text }: { lang: string; text: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), COPIED_MS);
    return () => window.clearTimeout(timer);
  }, [copied]);
  const label = copied ? "Copied" : "Copy code";
  return (
    <div className="bg-code overflow-hidden rounded-xl border font-sans">
      <div className="text-muted-foreground flex h-9 items-center justify-between border-b pr-1.5 pl-4 text-xs">
        <span className="font-mono">{lang || "code"}</span>
        <button
          type="button"
          aria-label={label}
          title={label}
          onClick={() => {
            navigator.clipboard.writeText(text).then(
              () => setCopied(true),
              () => undefined,
            );
          }}
          className="hover:bg-muted hover:text-foreground focus-visible:ring-ring inline-flex size-7 items-center justify-center rounded-md transition-colors outline-none focus-visible:ring-2"
        >
          {copied ? (
            <Check className="text-success size-3.5" aria-hidden="true" />
          ) : (
            <Copy className="size-3.5" aria-hidden="true" />
          )}
        </button>
      </div>
      <pre className="overflow-x-auto px-4 py-3 text-[0.8125rem] leading-6">
        <code className="font-mono">{text}</code>
      </pre>
    </div>
  );
}

function renderBlock(block: Block, ctx: Context, key: number, caret?: ReactNode): ReactNode {
  switch (block.type) {
    case "heading": {
      // The page owns the h1/h2; answers start at h3.
      const Tag = `h${Math.min(6, Math.max(3, block.level + 2))}` as "h3" | "h4" | "h5" | "h6";
      return (
        <Tag key={key} className={HEADING_CLASS[block.level]}>
          {renderInline(block.inline, ctx)}
        </Tag>
      );
    }
    case "paragraph":
      return (
        <p key={key}>
          {renderInline(block.inline, ctx)}
          {caret}
        </p>
      );
    case "code":
      return <CodeBlock key={key} lang={block.lang} text={block.text} />;
    case "quote":
      return (
        <blockquote
          key={key}
          className="text-muted-foreground border-border-strong flex flex-col gap-3 border-l-2 pl-4"
        >
          {block.blocks.map((inner, index) => renderBlock(inner, ctx, index))}
        </blockquote>
      );
    case "list":
      return renderList(block, ctx, key);
    case "rule":
      return <hr key={key} className="border-border my-1" />;
    case "table":
      return (
        <div
          key={key}
          className="bg-surface overflow-x-auto rounded-xl border font-sans"
          data-testid="answer-table"
        >
          <table className="w-full border-collapse text-left text-sm tabular-nums">
            <thead className="bg-surface-muted">
              <tr>
                {block.header.map((cell, index) => (
                  <th
                    key={index}
                    scope="col"
                    className="text-muted-foreground px-3.5 py-2.5 align-bottom text-xs font-semibold"
                  >
                    {renderInline(cell, ctx)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex} className="hover:bg-surface-muted/60 border-t transition-colors">
                  {row.map((cell, index) => (
                    <td key={index} className="px-3.5 py-2.5 align-top leading-relaxed">
                      {renderInline(cell, ctx)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
  }
}

/** A blinking bar at the end of text that is still arriving. */
const CARET = (
  <span
    aria-hidden="true"
    data-testid="stream-caret"
    className="bg-foreground/70 animate-caret ml-0.5 inline-block h-[1.05em] w-[2px] translate-y-[0.18em] rounded-full"
  />
);

export function MarkdownView({
  text,
  citations,
  webSources = NO_WEB_SOURCES,
  conversationId,
  streaming = false,
  className,
}: {
  text: string;
  citations: ReadonlyMap<string, Citation>;
  webSources?: ReadonlyMap<string, WebSource>;
  conversationId: string | null;
  /** The text is still arriving: a caret follows a trailing paragraph. */
  streaming?: boolean;
  /** Typography of the reading text (answers use the serif reading style). */
  className?: string;
}) {
  const ctx: Context = { citations, webSources, conversationId };
  const blocks = parseMarkdown(text);
  return (
    <div className={cn("text-prose flex flex-col gap-4 break-words", className)}>
      {blocks.map((block, index) =>
        renderBlock(block, ctx, index, streaming && index === blocks.length - 1 ? CARET : null),
      )}
    </div>
  );
}
