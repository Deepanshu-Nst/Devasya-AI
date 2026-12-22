"use client";

import { Check, Crosshair, FileText, X } from "lucide-react";
import type { Route } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { Badge } from "@devasya/ui/components/badge";
import { Button } from "@devasya/ui/components/button";
import { Spinner } from "@devasya/ui/components/spinner";

import { isApiError } from "@/lib/api/errors";
import type { Explanation, GraphEvidence } from "@/lib/api/graph-schemas";

import { evidenceHref } from "./insights";
import {
  basisLabel,
  edgeTypeLabel,
  factLabel,
  factTone,
  formatPercent,
  nodeTypeLabel,
} from "./labels";
import { useDecideEdge, useGraphEdge, useGraphNode } from "./use-graph";

export function graphErrorMessage(error: unknown): string {
  if (isApiError(error)) {
    if (error.kind === "not-found") return "This item is no longer in the graph.";
    if (error.kind === "forbidden") return "You do not have permission to do that.";
    if (error.kind === "network") return "Can't reach Devasya. Check your connection.";
    if (error.kind === "conflict") return "That decision is not possible in the current state.";
  }
  return "Something went wrong. Please try again.";
}

export function LoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-2 text-sm">
      <p className="text-destructive">{graphErrorMessage(error)}</p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}

export function Loading({ label }: { label: string }) {
  return (
    <p className="text-muted-foreground flex items-center gap-2 text-sm">
      <Spinner label={label} /> {label}…
    </p>
  );
}

/** Confirmed facts read as such; everything else carries its status, dashed. */
export function FactStatusBadge({ status }: { status: string }) {
  const tone = factTone(status);
  return (
    <Badge
      variant={tone === "confirmed" ? "success" : tone === "rejected" ? "destructive" : "outline"}
      className={tone === "inferred" ? "border-dashed" : ""}
      data-testid="fact-status"
      data-fact-status={tone}
    >
      {factLabel(status)}
    </Badge>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col">
      <dt className="text-muted-foreground text-xs">{label}</dt>
      <dd className="text-sm break-words">{children}</dd>
    </div>
  );
}

function ExplanationView({ explanation }: { explanation: Explanation }) {
  if (!explanation) return null;
  if (typeof explanation === "string") {
    return <p className="text-muted-foreground text-sm">{explanation}</p>;
  }
  const entries = Object.entries(explanation).filter(
    ([, value]) => value !== null && value !== undefined && typeof value !== "object",
  );
  if (entries.length === 0) return null;
  return (
    <dl className="text-muted-foreground grid grid-cols-[auto_1fr] gap-x-3 text-xs">
      {entries.map(([key, value]) => (
        <div key={key} className="contents">
          <dt>{key.replaceAll("_", " ")}</dt>
          <dd className="break-words">{String(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

function EvidenceList({ evidence }: { evidence: GraphEvidence[] }) {
  if (evidence.length === 0) {
    return <p className="text-muted-foreground text-sm">No evidence is stored for this item.</p>;
  }
  return (
    <ul className="flex flex-col gap-2" data-testid="graph-evidence">
      {evidence.map((item, index) => (
        <li
          key={`${item.page_id}:${item.source_block_id ?? ""}:${index}`}
          className="bg-surface-muted flex flex-col gap-0.5 rounded-md border p-2 text-xs"
          data-testid="graph-evidence-item"
        >
          <Link
            href={evidenceHref(item) as Route}
            className="text-accent flex items-center gap-1 font-medium underline-offset-2 hover:underline"
          >
            <FileText className="size-3.5" aria-hidden="true" />
            {item.page_title || "Untitled page"}
          </Link>
          {item.snippet ? (
            <span className="text-muted-foreground line-clamp-3">{item.snippet}</span>
          ) : null}
          <span className="text-muted-foreground">
            {[
              item.extraction_method,
              item.model_version,
              item.confidence !== null ? `confidence ${formatPercent(item.confidence)}` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function EntityPanel({
  nodeId,
  isCenter,
  onExplore,
}: {
  nodeId: string;
  isCenter: boolean;
  onExplore: (nodeId: string) => void;
}) {
  const detail = useGraphNode(nodeId);
  if (detail.isPending) return <Loading label="Loading entity" />;
  if (detail.isError)
    return <LoadError error={detail.error} onRetry={() => void detail.refetch()} />;
  const { node, evidence, degree, explanation } = detail.data;
  return (
    <section aria-label="Entity" className="flex flex-col gap-3" data-testid="entity-panel">
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-base font-semibold break-words" data-testid="entity-name">
            {node.name}
          </h2>
          <Badge variant="accent">{nodeTypeLabel(node.type, node.custom_type)}</Badge>
        </div>
        {node.summary ? <p className="text-muted-foreground text-sm">{node.summary}</p> : null}
      </header>
      <dl className="grid grid-cols-2 gap-2">
        {node.aliases.length > 0 ? (
          <Field label="Also known as">{node.aliases.join(", ")}</Field>
        ) : null}
        <Field label="Confidence">{formatPercent(node.confidence)}</Field>
        {node.mention_count !== null ? <Field label="Mentions">{node.mention_count}</Field> : null}
        {degree !== null ? <Field label="Connections">{degree}</Field> : null}
        {node.extraction_method ? (
          <Field label="Extraction method">
            <span className="font-mono text-xs">{node.extraction_method}</span>
          </Field>
        ) : null}
        {node.model_version ? (
          <Field label="Model version">
            <span className="font-mono text-xs">{node.model_version}</span>
          </Field>
        ) : null}
      </dl>
      <ExplanationView explanation={explanation} />
      {!isCenter ? (
        <Button
          variant="outline"
          size="sm"
          className="w-fit"
          onClick={() => onExplore(node.id)}
          data-testid="entity-explore"
        >
          <Crosshair aria-hidden="true" /> Explore from here
        </Button>
      ) : null}
      <div className="flex flex-col gap-1.5">
        <h3 className="text-sm font-medium">Evidence</h3>
        <EvidenceList evidence={evidence} />
      </div>
    </section>
  );
}

export function EdgePanel({
  edgeId,
  canDecide,
  names,
}: {
  edgeId: string;
  canDecide: boolean;
  /** Entity names known from the drawn neighbourhood. */
  names: ReadonlyMap<string, string>;
}) {
  const detail = useGraphEdge(edgeId);
  const decide = useDecideEdge();
  if (detail.isPending) return <Loading label="Loading relationship" />;
  if (detail.isError)
    return <LoadError error={detail.error} onRetry={() => void detail.refetch()} />;
  const { edge, evidence, explanation, source, target } = detail.data;
  const sourceName = source?.name ?? names.get(edge.source_node_id) ?? "Unknown entity";
  const targetName = target?.name ?? names.get(edge.target_node_id) ?? "Unknown entity";
  const tone = factTone(edge.status);
  const decidable = canDecide && tone !== "deleted";
  return (
    <section aria-label="Relationship" className="flex flex-col gap-3" data-testid="edge-panel">
      <header className="flex flex-col gap-1">
        <h2 className="text-base font-semibold break-words">
          {sourceName} <span className="text-muted-foreground">{edgeTypeLabel(edge.type)}</span>{" "}
          {targetName}
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          <FactStatusBadge status={edge.status} />
          {tone === "inferred" ? (
            <span className="text-muted-foreground text-xs">
              Extracted automatically and not verified. Not a source for answers.
            </span>
          ) : null}
        </div>
      </header>
      <dl className="grid grid-cols-2 gap-2">
        <Field label="Basis">{basisLabel(edge.basis)}</Field>
        <Field label="Confidence">{formatPercent(edge.confidence)}</Field>
        {edge.weight !== null ? <Field label="Weight">{edge.weight}</Field> : null}
        {edge.extraction_method ? (
          <Field label="Extraction method">
            <span className="font-mono text-xs">{edge.extraction_method}</span>
          </Field>
        ) : null}
        {edge.model_version ? (
          <Field label="Model version">
            <span className="font-mono text-xs">{edge.model_version}</span>
          </Field>
        ) : null}
        {edge.decided_at ? (
          <Field label="Decided">{new Date(edge.decided_at).toLocaleString()}</Field>
        ) : null}
      </dl>
      <ExplanationView explanation={explanation} />
      {decidable ? (
        <div className="flex flex-wrap items-center gap-2">
          {tone !== "confirmed" ? (
            <Button
              size="sm"
              disabled={decide.isPending}
              onClick={() => decide.mutate({ edgeId: edge.id, decision: "confirm" })}
              data-testid="edge-confirm"
            >
              <Check aria-hidden="true" /> Confirm
            </Button>
          ) : null}
          {tone !== "rejected" ? (
            <Button
              size="sm"
              variant="outline"
              disabled={decide.isPending}
              onClick={() => decide.mutate({ edgeId: edge.id, decision: "reject" })}
              data-testid="edge-reject"
            >
              <X aria-hidden="true" /> Reject
            </Button>
          ) : null}
        </div>
      ) : !canDecide ? (
        <p className="text-muted-foreground text-xs">
          Editors and owners can confirm or reject relationships.
        </p>
      ) : null}
      {decide.isError ? (
        <p role="alert" className="text-destructive text-sm">
          {graphErrorMessage(decide.error)}
        </p>
      ) : null}
      <div className="flex flex-col gap-1.5">
        <h3 className="text-sm font-medium">Evidence</h3>
        <EvidenceList evidence={evidence} />
      </div>
    </section>
  );
}
