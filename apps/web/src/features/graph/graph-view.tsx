"use client";

import { Network, Search } from "lucide-react";
import { useMemo, useState, type KeyboardEvent } from "react";

import { Button } from "@devasya/ui/components/button";
import { EmptyState } from "@devasya/ui/components/empty-state";
import { Spinner } from "@devasya/ui/components/spinner";
import { cn } from "@devasya/ui/lib/utils";

import { PageHeader } from "@/components/page-header";
import { NODE_TYPES, type EdgeStatus, type GraphStats } from "@/lib/api/graph-schemas";

import { canEditRole, useWorkspaceScope } from "../workspace/use-workspace";
import { useWorkspaceState } from "../workspace/workspace-provider";
import { EgoNetwork } from "./ego-network";
import { InsightsPanel, MergeCandidatesPanel } from "./insights-panel";
import { edgeTypeLabel, factLabel, nodeTypeLabel } from "./labels";
import { EdgePanel, EntityPanel, FactStatusBadge, LoadError, Loading } from "./panels";
import { useGraphNodes, useGraphStats, useNeighborhood } from "./use-graph";

type Tab = "explore" | "insights" | "merge";
const TABS: { id: Tab; label: string }[] = [
  { id: "explore", label: "Explore" },
  { id: "insights", label: "Insights" },
  { id: "merge", label: "Merge candidates" },
];

function sum(counts: Record<string, number> | undefined): number | null {
  return counts ? Object.values(counts).reduce((a, b) => a + b, 0) : null;
}

function StatsHeader({ stats }: { stats: GraphStats }) {
  const nodes = sum(stats.nodes_by_type);
  const confirmed = stats.edges_by_status?.confirmed;
  const inferred = stats.edges_by_status?.inferred;
  const items: { label: string; value: string }[] = [];
  if (nodes !== null) items.push({ label: "Entities", value: String(nodes) });
  if (confirmed !== undefined)
    items.push({ label: "Confirmed relationships", value: String(confirmed) });
  if (inferred !== undefined)
    items.push({ label: "Inferred relationships", value: String(inferred) });
  if (stats.pages?.extracted !== undefined)
    items.push({ label: "Pages extracted", value: String(stats.pages.extracted) });
  if (stats.pages?.pending !== undefined)
    items.push({ label: "Pages pending", value: String(stats.pages.pending) });
  if (stats.pages?.failed !== undefined)
    items.push({ label: "Pages failed", value: String(stats.pages.failed) });
  const versions: string[] = [];
  if (stats.extractor_version) versions.push(`extractor ${stats.extractor_version}`);
  if (Array.isArray(stats.model_versions)) versions.push(...stats.model_versions);
  else if (stats.model_versions) {
    for (const [task, version] of Object.entries(stats.model_versions)) {
      if (version) versions.push(`${task} ${version}`);
    }
  }
  return (
    <div className="flex flex-col gap-2" data-testid="graph-stats">
      {items.length > 0 ? (
        <dl className="flex flex-wrap gap-2">
          {items.map((item) => (
            <div key={item.label} className="bg-surface rounded-md border px-3 py-1.5">
              <dt className="text-muted-foreground text-xs">{item.label}</dt>
              <dd className="text-sm font-medium tabular-nums">{item.value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {stats.nodes_by_type && Object.keys(stats.nodes_by_type).length > 0 ? (
        <p className="text-muted-foreground text-xs">
          {Object.entries(stats.nodes_by_type)
            .filter(([, count]) => count > 0)
            .map(([type, count]) => `${nodeTypeLabel(type)} ${count}`)
            .join(" · ")}
        </p>
      ) : null}
      {versions.length > 0 ? (
        <details className="text-muted-foreground text-xs">
          <summary className="w-fit cursor-pointer select-none">Details</summary>
          <p className="mt-1" data-testid="graph-versions">
            Extraction: {versions.join(" · ")}
          </p>
        </details>
      ) : null}
    </div>
  );
}

function NodeSearch({
  onPick,
  activeId,
}: {
  onPick: (id: string) => void;
  activeId: string | null;
}) {
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const [type, setType] = useState<string>("");
  const nodes = useGraphNodes(query, type || null);
  const items = nodes.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <div className="flex flex-col gap-2">
      <form
        role="search"
        aria-label="Search the graph"
        className="flex flex-wrap gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          setQuery(draft.trim());
        }}
      >
        <input
          type="search"
          aria-label="Entity name"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Search people, projects, decisions…"
          // Full row on its own so the type filter and button never squeeze it (it used to
          // collapse to ~45 px in the 18rem sidebar).
          className="bg-surface-muted focus-visible:ring-ring h-9 min-w-[220px] flex-[1_1_100%] rounded-md border px-3 text-sm outline-none focus-visible:ring-2"
          data-testid="graph-search"
        />
        <select
          aria-label="Entity type"
          value={type}
          onChange={(event) => setType(event.target.value)}
          className="bg-surface-muted h-9 min-w-0 flex-1 rounded-md border px-2 text-sm"
          data-testid="graph-type-filter"
        >
          <option value="">All types</option>
          {NODE_TYPES.map((t) => (
            <option key={t} value={t}>
              {nodeTypeLabel(t)}
            </option>
          ))}
        </select>
        <Button type="submit" variant="outline" data-testid="graph-search-submit">
          <Search aria-hidden="true" /> Search
        </Button>
      </form>
      {nodes.isPending ? (
        <Loading label="Searching" />
      ) : nodes.isError ? (
        <LoadError error={nodes.error} onRetry={() => void nodes.refetch()} />
      ) : items.length === 0 ? (
        <p className="text-muted-foreground text-sm">
          {query || type ? "No entities match." : "No entities have been extracted yet."}
        </p>
      ) : (
        <>
          <ul
            aria-label="Entities"
            className="flex max-h-80 flex-col gap-1 overflow-y-auto"
            data-testid="graph-results"
          >
            {items.map((node) => (
              <li key={node.id}>
                <button
                  type="button"
                  onClick={() => onPick(node.id)}
                  aria-current={node.id === activeId ? "true" : undefined}
                  data-testid="graph-result"
                  className={cn(
                    "hover:bg-muted focus-visible:ring-ring flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-sm outline-none focus-visible:ring-2",
                    node.id === activeId && "bg-muted font-medium",
                  )}
                >
                  <span className="truncate">{node.name}</span>
                  <span className="text-muted-foreground shrink-0 text-xs">
                    {nodeTypeLabel(node.type, node.custom_type)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {nodes.hasNextPage ? (
            <Button
              variant="outline"
              size="sm"
              className="w-fit"
              disabled={nodes.isFetchingNextPage}
              onClick={() => void nodes.fetchNextPage()}
            >
              {nodes.isFetchingNextPage ? "Loading…" : "Load more"}
            </Button>
          ) : null}
        </>
      )}
    </div>
  );
}

function Explore({
  centerId,
  setCenterId,
  canDecide,
}: {
  centerId: string | null;
  setCenterId: (id: string) => void;
  canDecide: boolean;
}) {
  const [depth, setDepth] = useState<1 | 2>(1);
  const [edgeStatus, setEdgeStatus] = useState<EdgeStatus | "">("");
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null);
  const neighborhood = useNeighborhood(centerId, depth, edgeStatus || null);
  const names = useMemo(
    () => new Map((neighborhood.data?.nodes ?? []).map((n) => [n.id, n.name])),
    [neighborhood.data?.nodes],
  );

  const explore = (id: string) => {
    setCenterId(id);
    setSelectedNode(id);
    setSelectedEdge(null);
  };
  const panelNode = selectedNode ?? centerId;

  return (
    <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
      <aside className="flex flex-col gap-3">
        <NodeSearch onPick={explore} activeId={centerId} />
      </aside>
      <div className="flex min-w-0 flex-col gap-4">
        {centerId === null ? (
          <EmptyState
            icon={Network}
            title="Pick an entity"
            description="Search for a person, project or decision to see how it connects to the rest of your workspace."
            className="max-w-none"
          />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <fieldset className="flex items-center gap-2">
                <legend className="sr-only">Depth</legend>
                {([1, 2] as const).map((d) => (
                  <label key={d} className="flex items-center gap-1">
                    <input
                      type="radio"
                      name="graph-depth"
                      checked={depth === d}
                      onChange={() => setDepth(d)}
                      className="accent-accent"
                      data-testid={`graph-depth-${d}`}
                    />
                    {d === 1 ? "Direct connections" : "Two steps"}
                  </label>
                ))}
              </fieldset>
              <label className="flex items-center gap-2">
                Relationships
                <select
                  value={edgeStatus}
                  onChange={(event) => setEdgeStatus(event.target.value as EdgeStatus | "")}
                  className="bg-surface-muted h-8 rounded-md border px-2 text-sm"
                >
                  <option value="">Confirmed and inferred</option>
                  <option value="confirmed">Confirmed only</option>
                  <option value="inferred">Inferred only</option>
                </select>
              </label>
            </div>
            {neighborhood.isPending ? (
              <Loading label="Loading neighbourhood" />
            ) : neighborhood.isError ? (
              <LoadError error={neighborhood.error} onRetry={() => void neighborhood.refetch()} />
            ) : (
              <>
                <EgoNetwork
                  centerId={centerId}
                  subgraph={neighborhood.data}
                  selectedNodeId={selectedNode}
                  selectedEdgeId={selectedEdge}
                  onSelectNode={(id) => {
                    setSelectedNode(id);
                    setSelectedEdge(null);
                  }}
                  onSelectEdge={(id) => setSelectedEdge(id)}
                />
                <RelationshipList
                  subgraph={neighborhood.data}
                  names={names}
                  selectedEdgeId={selectedEdge}
                  onSelect={setSelectedEdge}
                />
              </>
            )}
            <div className="grid gap-4 xl:grid-cols-2">
              {panelNode ? (
                <div className="bg-surface rounded-lg border p-4">
                  <EntityPanel
                    key={panelNode}
                    nodeId={panelNode}
                    isCenter={panelNode === centerId}
                    onExplore={explore}
                  />
                </div>
              ) : null}
              {selectedEdge ? (
                <div className="bg-surface rounded-lg border p-4">
                  <EdgePanel
                    key={selectedEdge}
                    edgeId={selectedEdge}
                    canDecide={canDecide}
                    names={names}
                  />
                </div>
              ) : null}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/** The drawn relationships as a list: the non-visual way to reach every edge. */
function RelationshipList({
  subgraph,
  names,
  selectedEdgeId,
  onSelect,
}: {
  subgraph: {
    edges: {
      id: string;
      source_node_id: string;
      target_node_id: string;
      type: string;
      status: string;
    }[];
  };
  names: ReadonlyMap<string, string>;
  selectedEdgeId: string | null;
  onSelect: (edgeId: string) => void;
}) {
  if (subgraph.edges.length === 0) {
    return <p className="text-muted-foreground text-sm">No relationships for this entity yet.</p>;
  }
  return (
    <details className="text-sm" open={subgraph.edges.length <= 8}>
      <summary className="cursor-pointer font-medium">
        Relationships ({subgraph.edges.length})
      </summary>
      <ul className="mt-2 flex flex-col gap-1" data-testid="graph-relationships">
        {subgraph.edges.map((edge) => (
          <li key={edge.id}>
            <button
              type="button"
              onClick={() => onSelect(edge.id)}
              aria-current={edge.id === selectedEdgeId ? "true" : undefined}
              aria-label={`${names.get(edge.source_node_id) ?? "?"} ${edgeTypeLabel(edge.type)} ${names.get(edge.target_node_id) ?? "?"}, ${factLabel(edge.status)}`}
              data-testid="graph-relationship"
              data-edge-id={edge.id}
              className={cn(
                "hover:bg-muted focus-visible:ring-ring flex w-full flex-wrap items-center gap-2 rounded-md px-2 py-1 text-left outline-none focus-visible:ring-2",
                edge.id === selectedEdgeId && "bg-muted",
              )}
            >
              <FactStatusBadge status={edge.status} />
              <span>
                {names.get(edge.source_node_id) ?? "?"}{" "}
                <span className="text-muted-foreground">{edgeTypeLabel(edge.type)}</span>{" "}
                {names.get(edge.target_node_id) ?? "?"}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
}

function onTabKey(event: KeyboardEvent<HTMLDivElement>, current: Tab, select: (tab: Tab) => void) {
  const index = TABS.findIndex((t) => t.id === current);
  let next = index;
  if (event.key === "ArrowRight") next = (index + 1) % TABS.length;
  else if (event.key === "ArrowLeft") next = (index - 1 + TABS.length) % TABS.length;
  else return;
  event.preventDefault();
  select(TABS[next]!.id);
  document.getElementById(`graph-tab-${TABS[next]!.id}`)?.focus();
}

export function GraphView() {
  const workspace = useWorkspaceState();
  const scope = useWorkspaceScope();
  const stats = useGraphStats();
  const [tab, setTab] = useState<Tab>("explore");
  const [centerId, setCenterId] = useState<string | null>(null);

  if (workspace.status === "loading") {
    return (
      <p className="text-muted-foreground flex items-center gap-2 text-sm">
        <Spinner label="Loading workspace" /> Loading…
      </p>
    );
  }
  if (workspace.status === "error") {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-destructive">Could not load your workspace.</p>
        <Button variant="outline" size="sm" onClick={workspace.retry}>
          Retry
        </Button>
      </div>
    );
  }
  const canDecide = scope ? canEditRole(scope.role) : false;

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-4">
      <PageHeader
        title="Knowledge Graph"
        description="People, projects, decisions and notes extracted from your pages. Inferred relationships are not verified until a structural fact or a person confirms them."
      />
      {stats.isPending ? (
        <Loading label="Loading graph statistics" />
      ) : stats.isError ? (
        <LoadError error={stats.error} onRetry={() => void stats.refetch()} />
      ) : (
        <StatsHeader stats={stats.data} />
      )}
      <div
        role="tablist"
        aria-label="Knowledge graph views"
        className="flex gap-1 border-b"
        onKeyDown={(event) => onTabKey(event, tab, setTab)}
      >
        {TABS.map((t) => (
          <button
            key={t.id}
            id={`graph-tab-${t.id}`}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            aria-controls={`graph-panel-${t.id}`}
            tabIndex={tab === t.id ? 0 : -1}
            onClick={() => setTab(t.id)}
            className={cn(
              "focus-visible:ring-ring -mb-px border-b-2 px-3 py-2 text-sm font-medium outline-none focus-visible:ring-2",
              tab === t.id
                ? "border-accent text-foreground"
                : "text-muted-foreground hover:text-foreground border-transparent",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`graph-panel-${tab}`}
        aria-labelledby={`graph-tab-${tab}`}
        className="outline-none"
      >
        {tab === "explore" ? (
          <Explore centerId={centerId} setCenterId={setCenterId} canDecide={canDecide} />
        ) : tab === "insights" ? (
          <InsightsPanel
            onExplore={(id) => {
              setCenterId(id);
              setTab("explore");
            }}
          />
        ) : (
          <MergeCandidatesPanel canDecide={canDecide} />
        )}
      </div>
    </div>
  );
}
