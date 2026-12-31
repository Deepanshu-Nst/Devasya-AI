import type { GraphEdge, GraphNode } from "@/lib/api/graph-schemas";

import { isDashed } from "./labels";

/**
 * Deterministic radial layout of an ego network: the centre node, a ring for depth 1 and an
 * outer ring for depth 2. The same input always gives the same picture: ring members are
 * ordered by type, name and id, and each depth-2 node sits next to its depth-1 parent.
 * The number of drawn nodes is bounded by `maxNodes`.
 */

export interface PlacedNode {
  id: string;
  node: GraphNode;
  depth: 0 | 1 | 2;
  x: number;
  y: number;
  /** Radians, 0 = right, measured clockwise in screen coordinates. */
  angle: number;
}

export interface PlacedEdge {
  id: string;
  edge: GraphEdge;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  /** Midpoint, where the edge type label is drawn. */
  mx: number;
  my: number;
  dashed: boolean;
}

export interface EgoLayout {
  nodes: PlacedNode[];
  edges: PlacedEdge[];
  width: number;
  height: number;
  /** Nodes of the subgraph that were not drawn (beyond depth 2 or over `maxNodes`). */
  hiddenNodes: number;
  /** Edges not drawn because an end was not drawn. */
  hiddenEdges: number;
}

export interface LayoutOptions {
  maxNodes?: number;
  innerRadius?: number;
  outerRadius?: number;
  margin?: number;
}

export const DEFAULT_MAX_NODES = 60;

function compareNodes(a: GraphNode, b: GraphNode): number {
  return (
    a.type.localeCompare(b.type) ||
    a.name.localeCompare(b.name) ||
    (a.id < b.id ? -1 : a.id > b.id ? 1 : 0)
  );
}

const round = (value: number) => Math.round(value * 100) / 100;

export function layoutEgoNetwork(
  centerId: string,
  nodes: readonly GraphNode[],
  edges: readonly GraphEdge[],
  options: LayoutOptions = {},
): EgoLayout {
  const maxNodes = Math.max(1, options.maxNodes ?? DEFAULT_MAX_NODES);
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const center = byId.get(centerId);
  if (!center) {
    return {
      nodes: [],
      edges: [],
      width: 0,
      height: 0,
      hiddenNodes: nodes.length,
      hiddenEdges: edges.length,
    };
  }

  // Undirected adjacency (edges are drawn regardless of direction).
  const adjacency = new Map<string, Set<string>>();
  for (const edge of edges) {
    if (!byId.has(edge.source_node_id) || !byId.has(edge.target_node_id)) continue;
    if (!adjacency.has(edge.source_node_id)) adjacency.set(edge.source_node_id, new Set());
    if (!adjacency.has(edge.target_node_id)) adjacency.set(edge.target_node_id, new Set());
    adjacency.get(edge.source_node_id)!.add(edge.target_node_id);
    adjacency.get(edge.target_node_id)!.add(edge.source_node_id);
  }
  const neighbours = (id: string) =>
    [...(adjacency.get(id) ?? [])].map((n) => byId.get(n)!).sort(compareNodes);

  // Ring 1: direct neighbours, bounded.
  let budget = maxNodes - 1;
  const ring1 = neighbours(centerId).slice(0, Math.max(0, budget));
  budget -= ring1.length;
  const placedIds = new Set<string>([centerId, ...ring1.map((n) => n.id)]);

  // Ring 2: neighbours of ring-1 nodes, grouped under their first parent (ring-1 order).
  const ring2: { node: GraphNode; parentIndex: number }[] = [];
  ring1.forEach((parent, parentIndex) => {
    for (const child of neighbours(parent.id)) {
      if (budget <= 0) return;
      if (placedIds.has(child.id)) continue;
      placedIds.add(child.id);
      ring2.push({ node: child, parentIndex });
      budget -= 1;
    }
  });

  const hasOuter = ring2.length > 0;
  const inner = options.innerRadius ?? (hasOuter ? 130 : 150);
  const outer = options.outerRadius ?? inner * 2;
  const margin = options.margin ?? 110;
  const radius = hasOuter ? outer : ring1.length > 0 ? inner : 0;
  const size = 2 * (radius + margin);
  const cx = size / 2;
  const cy = size / 2;

  const placed: PlacedNode[] = [{ id: center.id, node: center, depth: 0, x: cx, y: cy, angle: 0 }];
  const start = -Math.PI / 2; // first node at the top
  ring1.forEach((node, index) => {
    const angle = start + (2 * Math.PI * index) / ring1.length;
    placed.push({
      id: node.id,
      node,
      depth: 1,
      x: round(cx + inner * Math.cos(angle)),
      y: round(cy + inner * Math.sin(angle)),
      angle,
    });
  });

  // Outer ring: evenly spaced, in parent order, so children sit near their parent.
  ring2.forEach(({ node }, index) => {
    const angle =
      start + (2 * Math.PI * index) / ring2.length + Math.PI / Math.max(ring2.length, 1) / 2;
    placed.push({
      id: node.id,
      node,
      depth: 2,
      x: round(cx + outer * Math.cos(angle)),
      y: round(cy + outer * Math.sin(angle)),
      angle,
    });
  });

  const position = new Map(placed.map((p) => [p.id, p]));
  const drawn: PlacedEdge[] = [];
  const sortedEdges = [...edges].sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  for (const edge of sortedEdges) {
    const a = position.get(edge.source_node_id);
    const b = position.get(edge.target_node_id);
    if (!a || !b) continue;
    drawn.push({
      id: edge.id,
      edge,
      x1: a.x,
      y1: a.y,
      x2: b.x,
      y2: b.y,
      mx: round((a.x + b.x) / 2),
      my: round((a.y + b.y) / 2),
      dashed: isDashed(edge.status),
    });
  }

  return {
    nodes: placed,
    edges: drawn,
    width: size,
    height: size,
    hiddenNodes: nodes.length - placed.length,
    hiddenEdges: edges.length - drawn.length,
  };
}

/** Shortens a label for the drawing; the full name stays in the accessible label. */
export function shortLabel(name: string, max = 22): string {
  return name.length <= max ? name : `${name.slice(0, max - 1)}…`;
}
