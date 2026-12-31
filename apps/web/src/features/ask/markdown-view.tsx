import type { ReactNode } from "react";

import type { Citation } from "@/lib/api/ask-schemas";

import { CitationChip } from "./citation-chip";
import { parseMarkdown, type Block, type Inline, type ListNode } from "./markdown";

interface Context {
  /** Validated citations from the final message. Empty while streaming. */
  citations: ReadonlyMap<string, Citation>;
  conversationId: string | null;
}

function renderInline(nodes: Inline[], ctx: Context): ReactNode[] {
  return nodes.map((node, index) => {
    switch (node.type) {
      case "text":
        return node.text;
      case "break":
        return <br key={index} />;
      case "code":
        return (
          <code key={index} className="bg-muted rounded px-1 py-0.5 font-mono text-[0.85em]">
            {node.text}
          </code>
        );
      case "strong":
        return <strong key={index}>{renderInline(node.children, ctx)}</strong>;
      case "em":
        return <em key={index}>{renderInline(node.children, ctx)}</em>;
      case "link":
        return (
          <a
            key={index}
            href={node.href}
            target="_blank"
            rel="noopener noreferrer nofollow"
            className="text-accent underline underline-offset-2"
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
              const citation = ctx.citations.get(ref);
              return citation ? (
                <CitationChip key={ref} citation={citation} conversationId={ctx.conversationId} />
              ) : (
                <span key={ref} className="text-muted-foreground mx-0.5 text-xs">
                  [{ref}]
                </span>
              );
            })}
          </span>
        );
    }
  });
}

function renderList(list: ListNode, ctx: Context, key: number): ReactNode {
  const Tag = list.ordered ? "ol" : "ul";
  return (
    <Tag
      key={key}
      className={`${list.ordered ? "list-decimal" : "list-disc"} flex flex-col gap-1 pl-6`}
    >
      {list.items.map((item, index) => (
        <li key={index}>
          {renderInline(item.inline, ctx)}
          {item.children.map((child, childIndex) => renderList(child, ctx, childIndex))}
        </li>
      ))}
    </Tag>
  );
}

const HEADING_CLASS: Record<number, string> = {
  1: "text-lg font-semibold",
  2: "text-base font-semibold",
  3: "text-base font-medium",
  4: "text-sm font-semibold",
  5: "text-sm font-medium",
  6: "text-sm font-medium",
};

function renderBlock(block: Block, ctx: Context, key: number): ReactNode {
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
      return <p key={key}>{renderInline(block.inline, ctx)}</p>;
    case "code":
      return (
        <pre key={key} className="bg-muted overflow-x-auto rounded-md p-3 text-xs">
          <code className="font-mono">{block.text}</code>
        </pre>
      );
    case "quote":
      return (
        <blockquote key={key} className="text-muted-foreground border-l-2 pl-3">
          {block.blocks.map((inner, index) => renderBlock(inner, ctx, index))}
        </blockquote>
      );
    case "list":
      return renderList(block, ctx, key);
    case "rule":
      return <hr key={key} className="border-border" />;
    case "table":
      return (
        <div key={key} className="overflow-x-auto" data-testid="answer-table">
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr>
                {block.header.map((cell, index) => (
                  <th
                    key={index}
                    scope="col"
                    className="border-b px-2 py-1.5 align-bottom font-medium"
                  >
                    {renderInline(cell, ctx)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex} className="border-b last:border-b-0">
                  {row.map((cell, index) => (
                    <td key={index} className="px-2 py-1.5 align-top">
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

export function MarkdownView({
  text,
  citations,
  conversationId,
}: {
  text: string;
  citations: ReadonlyMap<string, Citation>;
  conversationId: string | null;
}) {
  const ctx: Context = { citations, conversationId };
  return (
    <div className="flex flex-col gap-3 text-sm leading-relaxed break-words">
      {parseMarkdown(text).map((block, index) => renderBlock(block, ctx, index))}
    </div>
  );
}
