import { describe, expect, it } from "vitest";

import type { GraphEdge, GraphNode } from "@/lib/api/graph-schemas";

import { layoutEgoNetwork, shortLabel } from "./layout";

const uuid = (n: number) => `00000000-0000-4000-8000-${n.toString().padStart(12, "0")}`;

function node(n: number, name: string, type = "person"): GraphNode {
  return {
    id: uuid(n),
    type,
    custom_type: null,
    name,
    aliases: [],
    summary: null,
    confidence: 0.8,
    mention_count: 1,
    page_id: null,
    extraction_method: "pattern",
    model_version: "v1",
    created_at: null,
    updated_at: null,
  };
}

let edgeCounter = 1000;
function edge(a: number, b: number, status: GraphEdge["status"] = "inferred"): GraphEdge {
  edgeCounter += 1;
  return {
    id: uuid(edgeCounter),
    source_node_id: uuid(a),
    target_node_id: uuid(b),
    type: "WORKS_ON",
    status,
    basis: status === "confirmed" ? "structural" : "extracted",
    confidence: 0.7,
    weight: 1,
    extraction_method: "pattern",
    model_version: "v1",
    decided_at: null,
  };
}

const center = node(1, "Apollo", "project");
const ring1 = [node(2, "Ana"), node(3, "Bo"), node(4, "Cy")];
const ring2 = [node(5, "Dee"), node(6, "Eve")];
const edges = [edge(1, 2, "confirmed"), edge(3, 1), edge(1, 4), edge(2, 5), edge(4, 6), edge(5, 6)];

describe("layoutEgoNetwork", () => {
  it("puts the centre in the middle, depth 1 on the inner ring and depth 2 outside", () => {
    const layout = layoutEgoNetwork(center.id, [center, ...ring1, ...ring2], edges);
    const c = layout.nodes.find((n) => n.depth === 0)!;
    expect(c.id).toBe(center.id);
    expect(c.x).toBe(layout.width / 2);
    expect(c.y).toBe(layout.height / 2);
    const dist = (n: { x: number; y: number }) => Math.hypot(n.x - c.x, n.y - c.y);
    const inner = layout.nodes.filter((n) => n.depth === 1);
    const outer = layout.nodes.filter((n) => n.depth === 2);
    expect(inner.map((n) => n.node.name)).toEqual(["Ana", "Bo", "Cy"]);
    expect(outer.map((n) => n.node.name)).toEqual(["Dee", "Eve"]);
    for (const n of inner) expect(dist(n)).toBeCloseTo(130, 0);
    for (const n of outer) expect(dist(n)).toBeCloseTo(260, 0);
    // First inner node sits at the top.
    expect(inner[0]!.x).toBeCloseTo(c.x, 1);
    expect(inner[0]!.y).toBeLessThan(c.y);
    expect(layout.edges).toHaveLength(edges.length);
    expect(layout.hiddenNodes).toBe(0);
  });

  it("is deterministic regardless of input order", () => {
    const a = layoutEgoNetwork(center.id, [center, ...ring1, ...ring2], edges);
    const b = layoutEgoNetwork(
      center.id,
      [...ring2].reverse().concat([...ring1].reverse(), [center]),
      [...edges].reverse(),
    );
    expect(b).toEqual(a);
  });

  it("is bounded by maxNodes and reports what it did not draw", () => {
    const many = Array.from({ length: 30 }, (_, i) =>
      node(100 + i, `P${i.toString().padStart(2, "0")}`),
    );
    const layout = layoutEgoNetwork(
      center.id,
      [center, ...many],
      many.map((n) => edge(1, Number(n.id.slice(-12)))),
      { maxNodes: 10 },
    );
    expect(layout.nodes).toHaveLength(10);
    expect(layout.hiddenNodes).toBe(21);
    expect(layout.edges).toHaveLength(9);
    expect(layout.hiddenEdges).toBe(21);
  });

  it("marks only confirmed edges solid", () => {
    const layout = layoutEgoNetwork(center.id, [center, ...ring1], edges.slice(0, 3));
    const byStatus = Object.fromEntries(layout.edges.map((e) => [e.edge.status, e.dashed]));
    expect(byStatus).toEqual({ confirmed: false, inferred: true });
  });

  it("handles an unknown centre and a lone node", () => {
    expect(layoutEgoNetwork(uuid(999), [center], []).nodes).toEqual([]);
    const alone = layoutEgoNetwork(center.id, [center], []);
    expect(alone.nodes).toHaveLength(1);
    expect(alone.width).toBeGreaterThan(0);
  });

  it("ignores edges whose ends are not in the subgraph", () => {
    const layout = layoutEgoNetwork(center.id, [center, ring1[0]!], [edge(1, 2), edge(1, 77)]);
    expect(layout.edges).toHaveLength(1);
    expect(layout.hiddenEdges).toBe(1);
  });
});

describe("shortLabel", () => {
  it("keeps short names and shortens long ones", () => {
    expect(shortLabel("Apollo")).toBe("Apollo");
    expect(shortLabel("A very long project name indeed", 10)).toBe("A very lo…");
  });
});
