import { toolLabel, stepFailureReason } from "../delegate/run-state";

/**
 * Readable view of a supervisor subtask's stored output (shapes from the API's
 * agents/multi/messages.py: ResearchFindings, KnowledgeReport, TaskPlan, ExecutionReport).
 * Unknown fields are not rendered here; the raw JSON stays available as technical detail.
 */
export interface OutputItem {
  text: string;
  /** Evidence labels such as "S1". */
  refs?: string[];
  note?: string;
}

export type OutputSection =
  | { kind: "text"; label: string; text: string }
  | { kind: "list"; label: string; items: OutputItem[] };

const MAX_TEXT = 1200;
const MAX_ITEMS = 30;

function text(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (!trimmed) return null;
  return trimmed.length > MAX_TEXT ? `${trimmed.slice(0, MAX_TEXT)}…` : trimmed;
}

function records(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value)
    ? value.filter((v): v is Record<string, unknown> => typeof v === "object" && v !== null)
    : [];
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.map(text).filter((v): v is string => v !== null) : [];
}

function refs(value: unknown): string[] | undefined {
  const list = strings(value);
  return list.length > 0 ? list : undefined;
}

function list(label: string, items: OutputItem[]): OutputSection | null {
  return items.length > 0 ? { kind: "list", label, items: items.slice(0, MAX_ITEMS) } : null;
}

const TEXT_FIELDS: [string, string][] = [
  ["summary", "Summary"],
  ["answer", "Answer"],
  ["text", "Answer"],
  ["objective", "Objective"],
  ["rationale", "Why"],
  ["reason", "Reason"],
];

const STRING_LISTS: [string, string][] = [
  ["open_questions", "Open questions"],
  ["blocked", "Blocked"],
  ["blockers", "Blockers"],
  ["missing_info", "Missing information"],
];

export function describeOutput(output: Record<string, unknown>): OutputSection[] {
  const sections: (OutputSection | null)[] = [];
  const seenText = new Set<string>();
  for (const [key, label] of TEXT_FIELDS) {
    const value = text(output[key]);
    if (value && !seenText.has(value)) {
      seenText.add(value);
      sections.push({ kind: "text", label, text: value });
    }
  }

  sections.push(
    list(
      "Facts",
      records(output.facts).flatMap((fact) => {
        const statement = text(fact.statement);
        if (!statement) return [];
        return [
          {
            text: statement,
            refs: refs(fact.evidence_refs),
            note: fact.status === "inferred" ? "inferred from connections" : undefined,
          },
        ];
      }),
    ),
  );
  sections.push(
    list(
      "Conflicts",
      records(output.conflicts).flatMap((c) => {
        const statement = text(c.statement);
        return statement ? [{ text: statement, refs: refs(c.evidence_refs) }] : [];
      }),
    ),
  );
  sections.push(
    list(
      "People, projects and topics",
      records(output.entities).flatMap((e) => {
        const name = text(e.name);
        return name ? [{ text: name, note: text(e.type) ?? undefined }] : [];
      }),
    ),
  );
  sections.push(
    list(
      "Related pages",
      records(output.related_pages).flatMap((p) => {
        const title = text(p.title) ?? "Untitled page";
        return [{ text: title, note: text(p.reason) ?? undefined }];
      }),
    ),
  );
  sections.push(
    list(
      "Possible duplicates",
      records(output.duplicates).map((d) => ({
        text: text(d.reason) ?? "Possible duplicate page",
      })),
    ),
  );
  sections.push(
    list(
      "Suggested updates",
      records(output.proposed_updates).flatMap((u) => {
        const summary = text(u.summary);
        return summary ? [{ text: summary }] : [];
      }),
    ),
  );
  sections.push(
    list(
      "Planned tasks",
      records(output.tasks).flatMap((t) => {
        const title = text(t.title);
        if (!title) return [];
        const tool = text(t.tool);
        return [{ text: title, note: tool ? toolLabel(tool) : undefined }];
      }),
    ),
  );
  sections.push(
    list(
      "Steps taken",
      records(output.steps).flatMap((s) => {
        const tool = text(s.tool);
        if (!tool) return [];
        return [
          {
            text: toolLabel(tool),
            note:
              s.ok === true
                ? "done"
                : s.ok === false
                  ? stepFailureReason(text(s.error_code))
                  : undefined,
          },
        ];
      }),
    ),
  );
  for (const [key, label] of STRING_LISTS) {
    sections.push(
      list(
        label,
        strings(output[key]).map((value) => ({ text: value })),
      ),
    );
  }

  const citations = Array.isArray(output.citations) ? output.citations : [];
  const sourceItems: OutputItem[] = citations.flatMap((c) => {
    if (typeof c === "string") return text(c) ? [{ text: c }] : [];
    if (typeof c === "object" && c !== null) {
      const item = c as Record<string, unknown>;
      const title = text(item.page_title) ?? text(item.ref);
      return title ? [{ text: title, refs: text(item.ref) ? [String(item.ref)] : undefined }] : [];
    }
    return [];
  });
  sections.push(list("Sources", sourceItems));

  const proposals = new Set([
    ...strings(output.changeset_ids),
    ...strings(output.proposed_changesets),
  ]).size;
  if (proposals > 0) {
    sections.push({
      kind: "text",
      label: "Proposed changes",
      text: `${proposals} ${proposals === 1 ? "change was" : "changes were"} sent to Review.`,
    });
  }
  return sections.filter((s): s is OutputSection => s !== null);
}
