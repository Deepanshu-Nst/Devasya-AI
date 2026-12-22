import type { GraphEvidence, InsightItem } from "@/lib/api/graph-schemas";

/** Where an evidence item opens: the API route when it is an in-app page route, else the page. */
export function evidenceHref(evidence: GraphEvidence): string {
  const route = evidence.route;
  if (route && route.startsWith("/pages/") && !route.startsWith("//") && !route.includes("\\")) {
    return route;
  }
  const base = `/pages/${evidence.page_id}`;
  return evidence.source_block_id
    ? `${base}?block=${encodeURIComponent(evidence.source_block_id)}`
    : base;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function text(value: unknown): string | null {
  if (typeof value === "string" && value.trim() !== "") return value;
  if (typeof value === "object" && value !== null) {
    const item = value as Record<string, unknown>;
    return text(item.name) ?? text(item.label) ?? text(item.title);
  }
  return null;
}

function nodeIdOf(value: unknown): string | null {
  if (typeof value === "string" && UUID.test(value)) return value;
  if (typeof value === "object" && value !== null) {
    const item = value as Record<string, unknown>;
    return nodeIdOf(item.id) ?? nodeIdOf(item.node_id);
  }
  return null;
}

export interface InsightLine {
  text: string;
  detail: string | null;
  /** Entity to explore, when the item names one. */
  nodeId: string | null;
  /** A number the server reported for the item (score, size, count), with its name. */
  metric: { name: string; value: number } | null;
  /** Names of member entities (communities), bounded. */
  members: string[];
}

const METRIC_KEYS = ["score", "centrality", "pagerank", "degree", "size", "count", "confidence"];

/**
 * Plain-language line for one insight item. The insight shapes are not fixed by the
 * contract, so the common field names are read and nothing else is assumed.
 */
export function describeInsight(item: InsightItem): InsightLine {
  const node = item.node ?? null;
  let line =
    text(node) ??
    text(item.name) ??
    text(item.label) ??
    text(item.title) ??
    text(item.description) ??
    text(item.reason) ??
    null;
  const source = text(item.source) ?? text(item.a);
  const target = text(item.target) ?? text(item.b);
  const relation = text(item.type) ?? text(item.edge_type);
  if (source && target) {
    const pair = relation
      ? `${source} ${relation.toLowerCase().replaceAll("_", " ")} ${target}`
      : `${source} and ${target}`;
    line = line && line !== source ? `${pair}: ${line}` : pair;
  }
  let metric: InsightLine["metric"] = null;
  for (const key of METRIC_KEYS) {
    const value = item[key];
    if (typeof value === "number" && Number.isFinite(value)) {
      metric = { name: key, value };
      break;
    }
  }
  const rawMembers = Array.isArray(item.nodes)
    ? item.nodes
    : Array.isArray(item.members)
      ? item.members
      : [];
  const members = rawMembers
    .map(text)
    .filter((m): m is string => m !== null)
    .slice(0, 12);
  const detail =
    text(item.reason) && text(item.reason) !== line
      ? text(item.reason)
      : text(item.description) && text(item.description) !== line
        ? text(item.description)
        : null;
  return {
    text: line ?? (members.length > 0 ? `${members.length} connected entities` : "Unnamed item"),
    detail,
    nodeId: nodeIdOf(node) ?? nodeIdOf(item.node_id) ?? nodeIdOf(item.id),
    metric,
    members,
  };
}

export function formatMetric(metric: InsightLine["metric"]): string | null {
  if (!metric) return null;
  const value = Number.isInteger(metric.value) ? String(metric.value) : metric.value.toFixed(3);
  return `${metric.name} ${value}`;
}
