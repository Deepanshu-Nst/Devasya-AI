"use client";

import { useMemo, useState, type KeyboardEvent } from "react";

import { cn } from "@devasya/ui/lib/utils";

import type { Subgraph } from "@/lib/api/graph-schemas";

import { edgeTypeLabel, factLabel, nodeTypeLabel } from "./labels";
import { layoutEgoNetwork, shortLabel, type PlacedNode } from "./layout";

const NODE_RADIUS = { 0: 16, 1: 11, 2: 8 } as const;

function activate(event: KeyboardEvent, action: () => void) {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    action();
  }
}

function labelAnchor(node: PlacedNode): {
  dx: number;
  dy: number;
  anchor: "start" | "middle" | "end";
} {
  if (node.depth === 0) return { dx: 0, dy: NODE_RADIUS[0] + 16, anchor: "middle" };
  const r = NODE_RADIUS[node.depth] + 6;
  const cos = Math.cos(node.angle);
  const sin = Math.sin(node.angle);
  const anchor = Math.abs(cos) < 0.3 ? "middle" : cos > 0 ? "start" : "end";
  return { dx: cos * r, dy: sin * r + (Math.abs(cos) < 0.3 ? (sin > 0 ? 10 : -4) : 4), anchor };
}

/**
 * The ego network as an SVG. Nodes and edges are keyboard focusable (Tab), Enter/Space opens
 * their panel; the edge type label appears on hover or focus. Confirmed edges are solid,
 * everything else is dashed and labelled with its status.
 */
export function EgoNetwork({
  centerId,
  subgraph,
  selectedNodeId,
  selectedEdgeId,
  onSelectNode,
  onSelectEdge,
}: {
  centerId: string;
  subgraph: Subgraph;
  selectedNodeId: string | null;
  selectedEdgeId: string | null;
  onSelectNode: (nodeId: string) => void;
  onSelectEdge: (edgeId: string) => void;
}) {
  const layout = useMemo(
    () => layoutEgoNetwork(centerId, subgraph.nodes, subgraph.edges),
    [centerId, subgraph.nodes, subgraph.edges],
  );
  const [active, setActive] = useState<string | null>(null);
  const names = useMemo(
    () => new Map(subgraph.nodes.map((node) => [node.id, node.name])),
    [subgraph.nodes],
  );

  if (layout.nodes.length === 0) {
    return <p className="text-muted-foreground text-sm">This entity is not in the graph.</p>;
  }

  return (
    <div className="flex flex-col gap-2">
      {subgraph.truncated || layout.hiddenNodes > 0 ? (
        <p role="note" className="text-muted-foreground text-xs" data-testid="graph-truncated">
          Showing {layout.nodes.length} entities.{" "}
          {subgraph.truncated
            ? "The neighbourhood is larger than the server's limit; some connections are not shown."
            : `${layout.hiddenNodes} more ${layout.hiddenNodes === 1 ? "entity is" : "entities are"} not drawn to keep the view readable.`}
        </p>
      ) : null}
      <div className="bg-surface-muted overflow-auto rounded-lg border">
        <svg
          role="group"
          aria-label="Ego network"
          data-testid="ego-network"
          viewBox={`0 0 ${layout.width} ${layout.height}`}
          className="mx-auto block h-auto w-full max-w-[640px]"
        >
          <g>
            {layout.edges.map((placed) => {
              const { edge } = placed;
              const shown = active === edge.id || selectedEdgeId === edge.id;
              const source = names.get(edge.source_node_id) ?? "?";
              const target = names.get(edge.target_node_id) ?? "?";
              return (
                <g
                  key={placed.id}
                  role="button"
                  tabIndex={0}
                  aria-label={`${source} ${edgeTypeLabel(edge.type)} ${target}, ${factLabel(edge.status)}`}
                  aria-pressed={selectedEdgeId === edge.id}
                  data-testid="graph-edge"
                  data-edge-id={edge.id}
                  data-edge-status={edge.status}
                  className="cursor-pointer outline-none"
                  onClick={() => onSelectEdge(edge.id)}
                  onKeyDown={(event) => activate(event, () => onSelectEdge(edge.id))}
                  onMouseEnter={() => setActive(edge.id)}
                  onMouseLeave={() => setActive((v) => (v === edge.id ? null : v))}
                  onFocus={() => setActive(edge.id)}
                  onBlur={() => setActive((v) => (v === edge.id ? null : v))}
                >
                  {/* Wide transparent hit area. */}
                  <line
                    x1={placed.x1}
                    y1={placed.y1}
                    x2={placed.x2}
                    y2={placed.y2}
                    stroke="transparent"
                    strokeWidth={12}
                  />
                  <line
                    x1={placed.x1}
                    y1={placed.y1}
                    x2={placed.x2}
                    y2={placed.y2}
                    stroke={
                      shown
                        ? "var(--color-accent)"
                        : placed.dashed
                          ? "var(--color-muted-foreground)"
                          : "var(--color-foreground)"
                    }
                    strokeOpacity={shown ? 1 : placed.dashed ? 0.6 : 0.7}
                    strokeWidth={shown ? 2.5 : 1.5}
                    strokeDasharray={placed.dashed ? "5 4" : undefined}
                  />
                  {shown ? (
                    <text
                      x={placed.mx}
                      y={placed.my - 4}
                      textAnchor="middle"
                      className="fill-foreground text-[11px]"
                      paintOrder="stroke"
                      stroke="var(--color-surface)"
                      strokeWidth={4}
                    >
                      {edgeTypeLabel(edge.type)}
                      {placed.dashed ? ` (${factLabel(edge.status)})` : ""}
                    </text>
                  ) : null}
                </g>
              );
            })}
          </g>
          <g>
            {layout.nodes.map((placed) => {
              const r = NODE_RADIUS[placed.depth];
              const label = labelAnchor(placed);
              const selected = selectedNodeId === placed.id;
              return (
                <g
                  key={placed.id}
                  role="button"
                  tabIndex={0}
                  aria-label={`${placed.node.name}, ${nodeTypeLabel(placed.node.type, placed.node.custom_type)}${placed.depth === 0 ? ", centre" : `, ${placed.depth} ${placed.depth === 1 ? "step" : "steps"} away`}`}
                  aria-pressed={selected}
                  data-testid="graph-node"
                  data-node-id={placed.id}
                  data-depth={placed.depth}
                  className="group cursor-pointer outline-none"
                  onClick={() => onSelectNode(placed.id)}
                  onKeyDown={(event) => activate(event, () => onSelectNode(placed.id))}
                >
                  <circle
                    cx={placed.x}
                    cy={placed.y}
                    r={r + 4}
                    fill="none"
                    className={cn(
                      "stroke-transparent group-focus-visible:stroke-[color:var(--color-ring)]",
                      selected && "stroke-[color:var(--color-accent)]",
                    )}
                    strokeWidth={2}
                  />
                  <circle
                    cx={placed.x}
                    cy={placed.y}
                    r={r}
                    fill={placed.depth === 0 ? "var(--color-accent)" : "var(--color-surface)"}
                    stroke={placed.depth === 0 ? "var(--color-accent)" : "var(--color-foreground)"}
                    strokeOpacity={0.8}
                    strokeWidth={1.5}
                  />
                  <text
                    x={placed.x + label.dx}
                    y={placed.y + label.dy}
                    textAnchor={label.anchor}
                    className={cn(
                      "fill-foreground text-[11px]",
                      placed.depth === 0 && "text-[12px] font-semibold",
                    )}
                    paintOrder="stroke"
                    stroke="var(--color-surface-muted)"
                    strokeWidth={3}
                  >
                    {shortLabel(placed.node.name)}
                  </text>
                </g>
              );
            })}
          </g>
        </svg>
      </div>
      <p className="text-muted-foreground flex flex-wrap items-center gap-3 text-xs">
        <span className="inline-flex items-center gap-1">
          <svg width="24" height="6" aria-hidden="true">
            <line x1="0" y1="3" x2="24" y2="3" stroke="currentColor" strokeWidth="1.5" />
          </svg>
          Confirmed
        </span>
        <span className="inline-flex items-center gap-1">
          <svg width="24" height="6" aria-hidden="true">
            <line
              x1="0"
              y1="3"
              x2="24"
              y2="3"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeDasharray="5 4"
            />
          </svg>
          Inferred (not verified)
        </span>
        <span>Tab to move between entities and relationships, Enter to open.</span>
      </p>
    </div>
  );
}
