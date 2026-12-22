"use client";

import { Network } from "lucide-react";

import { Badge } from "@devasya/ui/components/badge";

import type { AskGraph } from "@/lib/api/graph-schemas";

import { edgeTypeLabel, factLabel, factTone, formatPercent, nodeTypeLabel } from "../graph/labels";

/**
 * The knowledge-graph context of an answer. Graph facts are context, never sources: the
 * citations below the answer remain the only sources.
 */
export function GraphContextPanel({ graph }: { graph: AskGraph | null }) {
  if (!graph || (graph.entities.length === 0 && graph.facts.length === 0)) return null;
  const version = graph.model_version ?? graph.extractor_version;
  return (
    <details
      data-testid="graph-context"
      className="bg-surface-muted group rounded-md border text-xs [&_summary::-webkit-details-marker]:hidden"
    >
      <summary className="hover:bg-muted focus-visible:ring-ring flex cursor-pointer list-none items-center gap-2 rounded-md px-3 py-2 font-medium outline-none focus-visible:ring-2">
        <Network className="size-3.5" aria-hidden="true" />
        Knowledge graph context
        <span className="text-muted-foreground font-normal">
          {graph.entities.length} {graph.entities.length === 1 ? "entity" : "entities"},{" "}
          {graph.facts.length} {graph.facts.length === 1 ? "fact" : "facts"}
        </span>
        {version ? (
          <Badge variant="outline" className="ml-auto font-mono" data-testid="graph-model-version">
            {version}
          </Badge>
        ) : null}
      </summary>
      <div className="flex flex-col gap-3 border-t px-3 py-2">
        <p className="text-muted-foreground">
          Relationships from the workspace knowledge graph. Inferred facts were extracted
          automatically and are not verified; they are not sources for the answer.
        </p>
        {graph.entities.length > 0 ? (
          <section aria-label="Entities" className="flex flex-col gap-1">
            <h5 className="text-muted-foreground font-medium tracking-wide uppercase">Entities</h5>
            <ul className="flex flex-wrap gap-1.5" data-testid="graph-entities">
              {graph.entities.map((entity, index) => (
                <li
                  key={entity.id ?? `${index}:${entity.name}`}
                  className="bg-surface rounded border px-1.5 py-0.5"
                >
                  {entity.name}
                  {entity.type ? (
                    <span className="text-muted-foreground"> · {nodeTypeLabel(entity.type)}</span>
                  ) : null}
                </li>
              ))}
            </ul>
          </section>
        ) : null}
        {graph.facts.length > 0 ? (
          <section aria-label="Facts" className="flex flex-col gap-1">
            <h5 className="text-muted-foreground font-medium tracking-wide uppercase">Facts</h5>
            <ul className="flex flex-col gap-1" data-testid="graph-facts">
              {graph.facts.map((fact, index) => {
                const tone = factTone(fact.status);
                return (
                  <li
                    key={`${index}:${fact.source}:${fact.type}:${fact.target}`}
                    data-testid="graph-fact"
                    data-fact-status={tone}
                    className="flex flex-wrap items-center gap-1.5"
                  >
                    <Badge
                      variant={tone === "confirmed" ? "success" : "outline"}
                      className={tone === "confirmed" ? "" : "border-dashed"}
                    >
                      {factLabel(fact.status)}
                    </Badge>
                    <span>
                      {fact.source}{" "}
                      <span className="text-muted-foreground">{edgeTypeLabel(fact.type)}</span>{" "}
                      {fact.target}
                    </span>
                    {fact.confidence !== null ? (
                      <span className="text-muted-foreground">
                        · confidence {formatPercent(fact.confidence)}
                      </span>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          </section>
        ) : null}
      </div>
    </details>
  );
}
