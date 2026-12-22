import { describe, expect, it } from "vitest";

import {
  graphEdgeDetailSchema,
  graphInsightsSchema,
  graphStatsSchema,
  mergeCandidateListSchema,
  subgraphSchema,
} from "@/lib/api/graph-schemas";

import { describeInsight, evidenceHref } from "./insights";
import { factLabel, factTone, formatPercent, isDashed, nodeTypeLabel } from "./labels";

const ID = "11111111-1111-4111-8111-111111111111";
const ID2 = "22222222-2222-4222-8222-222222222222";

describe("fact labelling", () => {
  it("labels only confirmed facts as confirmed; unknown statuses count as inferred", () => {
    expect(factLabel("confirmed")).toBe("Confirmed");
    expect(factLabel("inferred")).toBe("Inferred");
    expect(factLabel("something-new")).toBe("Inferred");
    expect(factLabel("rejected")).toBe("Rejected");
    expect(factTone("deleted")).toBe("deleted");
    expect(isDashed("confirmed")).toBe(false);
    expect(isDashed("inferred")).toBe(true);
    expect(isDashed("rejected")).toBe(true);
  });

  it("formats types and percentages", () => {
    expect(nodeTypeLabel("person")).toBe("Person");
    expect(nodeTypeLabel("custom", "release_train")).toBe("release train");
    expect(formatPercent(0.456)).toBe("46%");
    expect(formatPercent(null)).toBe("–");
  });
});

describe("evidenceHref", () => {
  const base = {
    page_id: ID,
    page_title: "Notes",
    snippet: "",
    confidence: null,
    extraction_method: null,
    model_version: null,
    created_at: null,
  };
  it("uses an in-app route from the API, else the page with the block", () => {
    expect(evidenceHref({ ...base, route: `/pages/${ID}?block=b1`, source_block_id: "b1" })).toBe(
      `/pages/${ID}?block=b1`,
    );
    expect(evidenceHref({ ...base, route: "https://evil.example", source_block_id: "b~1" })).toBe(
      `/pages/${ID}?block=b~1`,
    );
    expect(evidenceHref({ ...base, route: "//evil.example/pages/x", source_block_id: null })).toBe(
      `/pages/${ID}`,
    );
  });
});

describe("describeInsight", () => {
  it("reads names, pairs, metrics and members without inventing values", () => {
    expect(describeInsight({ node: { id: ID, name: "Ana" }, score: 0.42 })).toMatchObject({
      text: "Ana",
      nodeId: ID,
      metric: { name: "score", value: 0.42 },
    });
    expect(
      describeInsight({ source: { name: "Plan A" }, target: "Plan B", type: "CONTRADICTS" }),
    ).toMatchObject({ text: "Plan A contradicts Plan B", nodeId: null, metric: null });
    expect(describeInsight({ id: 3, size: 4, nodes: [{ name: "A" }, "B"] })).toMatchObject({
      text: "2 connected entities",
      members: ["A", "B"],
      metric: { name: "size", value: 4 },
    });
    expect(describeInsight({}).text).toBe("Unnamed item");
  });
});

describe("graph schemas", () => {
  it("parses a neighbourhood and defaults truncated to false", () => {
    const parsed = subgraphSchema.parse({
      nodes: [{ id: ID, type: "person", name: "Ana" }],
      edges: [
        {
          id: ID2,
          source_node_id: ID,
          target_node_id: ID2,
          type: "WORKS_ON",
          status: "inferred",
          basis: "extracted",
          confidence: 0.6,
        },
      ],
    });
    expect(parsed.truncated).toBe(false);
    expect(parsed.nodes[0]!.aliases).toEqual([]);
    expect(parsed.nodes[0]!.confidence).toBeNull();
  });

  it("keeps missing stats absent rather than zero", () => {
    const stats = graphStatsSchema.parse({ edges_by_status: { inferred: 3 } });
    expect(stats.nodes_by_type).toBeUndefined();
    expect(stats.edges_by_status).toEqual({ inferred: 3 });
  });

  it("accepts merge candidates as an array or an envelope", () => {
    const item = { id: ID, node_id: ID, duplicate_node_id: ID2, score: 0.9, status: "open" };
    expect(mergeCandidateListSchema.parse([item])).toHaveLength(1);
    expect(mergeCandidateListSchema.parse({ items: [item] })).toHaveLength(1);
  });

  it("parses edge detail and insights with defaults", () => {
    const detail = graphEdgeDetailSchema.parse({
      edge: {
        id: ID2,
        source_node_id: ID,
        target_node_id: ID2,
        type: "OWNS",
        status: "confirmed",
        basis: "user",
      },
      evidence: [{ page_id: ID, snippet: "Ana owns Apollo" }],
      explanation: "Confirmed by a person",
    });
    expect(detail.evidence[0]!.source_block_id).toBeNull();
    expect(detail.source).toBeNull();
    expect(graphInsightsSchema.parse({}).communities).toEqual([]);
  });
});
