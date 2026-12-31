"use client";

import { Check, Crosshair, X } from "lucide-react";
import { useState } from "react";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";

import type {
  GraphInsights,
  InsightItem,
  MergeCandidate,
  MergeCandidateStatus,
} from "@/lib/api/graph-schemas";

import { describeInsight, formatMetric } from "./insights";
import { formatPercent, nodeTypeLabel } from "./labels";
import { graphErrorMessage, LoadError, Loading } from "./panels";
import { useDecideMerge, useGraphInsights, useMergeCandidates } from "./use-graph";

const INSIGHT_SECTIONS: { key: keyof GraphInsights; title: string; empty: string }[] = [
  {
    key: "central_entities",
    title: "Central entities",
    empty: "No central entities yet.",
  },
  { key: "communities", title: "Communities", empty: "No communities were detected." },
  { key: "knowledge_gaps", title: "Knowledge gaps", empty: "No knowledge gaps were found." },
  { key: "contradictions", title: "Contradictions", empty: "No contradictions were found." },
  {
    key: "related_projects",
    title: "Related projects",
    empty: "No related projects were found.",
  },
];

function InsightList({
  items,
  empty,
  onExplore,
}: {
  items: InsightItem[];
  empty: string;
  onExplore: (nodeId: string) => void;
}) {
  if (items.length === 0) return <p className="text-muted-foreground text-sm">{empty}</p>;
  return (
    <ul className="flex flex-col gap-1.5">
      {items.map((item, index) => {
        const line = describeInsight(item);
        const metric = formatMetric(line.metric);
        return (
          <li
            key={`${index}:${line.text}`}
            className="bg-surface-muted flex flex-wrap items-start justify-between gap-2 rounded-md border p-2 text-sm"
            data-testid="insight-item"
          >
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="break-words">{line.text}</span>
              {line.detail ? (
                <span className="text-muted-foreground text-xs">{line.detail}</span>
              ) : null}
              {line.members.length > 0 ? (
                <span className="text-muted-foreground text-xs">{line.members.join(", ")}</span>
              ) : null}
            </div>
            <div className="flex items-center gap-2">
              {metric ? (
                <span className="text-muted-foreground text-xs tabular-nums">{metric}</span>
              ) : null}
              {line.nodeId ? (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onExplore(line.nodeId!)}
                  aria-label={`Explore ${line.text}`}
                >
                  <Crosshair aria-hidden="true" />
                </Button>
              ) : null}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function InsightsPanel({ onExplore }: { onExplore: (nodeId: string) => void }) {
  const insights = useGraphInsights(true);
  if (insights.isPending) return <Loading label="Loading insights" />;
  if (insights.isError) {
    return <LoadError error={insights.error} onRetry={() => void insights.refetch()} />;
  }
  return (
    <div className="grid gap-4 md:grid-cols-2" data-testid="graph-insights">
      {INSIGHT_SECTIONS.map((section) => (
        <section
          key={section.key}
          aria-label={section.title}
          className="bg-surface flex flex-col gap-2 rounded-lg border p-4"
        >
          <h2 className="text-sm font-semibold">{section.title}</h2>
          <InsightList
            items={insights.data[section.key]}
            empty={section.empty}
            onExplore={onExplore}
          />
        </section>
      ))}
    </div>
  );
}

const MERGE_STATUS_LABEL: Record<MergeCandidateStatus, string> = {
  open: "Open",
  approved: "Approved",
  merged: "Merged",
  dismissed: "Dismissed",
};

function CandidateSide({ name, type, id }: { name?: string; type?: string; id: string }) {
  return (
    <span className="flex flex-col">
      <span className="font-medium break-words">{name ?? `Entity ${id.slice(0, 8)}`}</span>
      {type ? <span className="text-muted-foreground text-xs">{nodeTypeLabel(type)}</span> : null}
    </span>
  );
}

function CandidateRow({ candidate, canDecide }: { candidate: MergeCandidate; canDecide: boolean }) {
  const decide = useDecideMerge();
  const reasons = Object.entries(candidate.reasons).filter(
    ([, value]) => typeof value !== "object" || value === null,
  );
  return (
    <li
      className="bg-surface flex flex-col gap-2 rounded-lg border p-3 text-sm"
      data-testid="merge-candidate"
      data-status={candidate.status}
    >
      <div className="grid grid-cols-[1fr_auto_1fr] items-start gap-2">
        <CandidateSide
          id={candidate.node_id}
          {...(candidate.node ? { name: candidate.node.name, type: candidate.node.type } : {})}
        />
        <span className="text-muted-foreground text-xs">may duplicate</span>
        <CandidateSide
          id={candidate.duplicate_node_id}
          {...(candidate.duplicate
            ? { name: candidate.duplicate.name, type: candidate.duplicate.type }
            : {})}
        />
      </div>
      <div className="text-muted-foreground flex flex-wrap items-center gap-2 text-xs">
        <Badge variant="outline">{MERGE_STATUS_LABEL[candidate.status]}</Badge>
        <span>Similarity {formatPercent(candidate.score)}</span>
        {reasons.map(([key, value]) => (
          <span key={key}>
            · {key.replaceAll("_", " ")}: {String(value)}
          </span>
        ))}
      </div>
      {canDecide && candidate.status === "open" ? (
        <div className="flex gap-2">
          <Button
            size="sm"
            disabled={decide.isPending}
            onClick={() => decide.mutate({ candidateId: candidate.id, decision: "approve" })}
            data-testid="merge-approve"
          >
            <Check aria-hidden="true" /> Approve merge
          </Button>
          <Button
            size="sm"
            variant="outline"
            disabled={decide.isPending}
            onClick={() => decide.mutate({ candidateId: candidate.id, decision: "dismiss" })}
            data-testid="merge-dismiss"
          >
            <X aria-hidden="true" /> Dismiss
          </Button>
        </div>
      ) : null}
      {decide.isError ? (
        <p role="alert" className="text-destructive text-xs">
          {graphErrorMessage(decide.error)}
        </p>
      ) : null}
    </li>
  );
}

export function MergeCandidatesPanel({ canDecide }: { canDecide: boolean }) {
  const [status, setStatus] = useState<MergeCandidateStatus>("open");
  const list = useMergeCandidates(status, true);
  return (
    <div className="flex flex-col gap-3" data-testid="merge-candidates">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-muted-foreground text-sm">
          Possible duplicates the graph did not merge automatically.{" "}
          {canDecide ? "Approved merges are carried out by the worker." : "Editors decide."}
        </p>
        <label className="flex items-center gap-2 text-sm">
          Status
          <select
            value={status}
            onChange={(event) => setStatus(event.target.value as MergeCandidateStatus)}
            className="bg-surface-muted h-8 rounded-md border px-2 text-sm"
          >
            {Object.entries(MERGE_STATUS_LABEL).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {list.isPending ? (
        <Loading label="Loading candidates" />
      ) : list.isError ? (
        <LoadError error={list.error} onRetry={() => void list.refetch()} />
      ) : list.data.length === 0 ? (
        <p className="text-muted-foreground text-sm">
          No {MERGE_STATUS_LABEL[status].toLowerCase()} candidates.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {list.data.map((candidate) => (
            <CandidateRow key={candidate.id} candidate={candidate} canDecide={canDecide} />
          ))}
        </ul>
      )}
    </div>
  );
}
