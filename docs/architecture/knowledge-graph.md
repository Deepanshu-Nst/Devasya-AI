# Knowledge graph (M7)

The knowledge graph is a rebuildable projection of workspace pages: entities (people,
organizations, projects, decisions, tasks, events, tools, products, topics), the
relationships between them, and the evidence block behind every fact. It lives in PostgreSQL
(ADR [0010](../decisions/0010-knowledge-graph-in-postgres.md)); GraphRAG retrieval on top of
it is described in [graphrag.md](graphrag.md). Contract:
[m6-m8-integration-contract.md](m6-m8-integration-contract.md) section 3.

Code: `apps/api/src/devasya_api/graph/` (`extract.py`, `resolve.py`, `store.py`,
`retrieval.py`, `analytics.py`, `service.py`, `ask.py`, `__main__.py`),
`workers/graph_jobs.py`, `api/v1/graph.py`, `domain/graph.py`, `tools/graph.py`,
`retrieval/graph_fusion.py`, `evaluation/graph_eval.py`.

## Schema (migration 0007)

| Table                 | Holds                                                                                                                                                                                                                                                                                      | Written by                                | Read by                             |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------- | ----------------------------------- |
| `kg_nodes`            | entity: type (+ `custom_type`), name, `normalized_name`, aliases, summary, properties (`alias_keys`, `role`), `page_id` (the page that _is_ this entity), status `active`/`merged`/`deleted`, confidence, `mention_count`, `extraction_method`, `model_version`, optional `name_embedding` | worker                                    | members (not the embedding columns) |
| `kg_edges`            | `source -TYPE-> target`, status `inferred`/`confirmed`/`rejected`/`deleted`, basis `structural`/`extracted`/`user`, confidence, weight, decision columns                                                                                                                                   | worker; editors/owners update status only | members                             |
| `kg_evidence`         | one row per (node or edge, page, block): snippet <= 300 chars, method, version, confidence, page version                                                                                                                                                                                   | worker                                    | members                             |
| `kg_page_state`       | per page: extracted version, status, content type (classifier), counts, error code                                                                                                                                                                                                         | worker                                    | members                             |
| `kg_merge_candidates` | possible duplicates with score and reasons; `open` -> `approved`/`dismissed` (editors) -> `merged` (worker)                                                                                                                                                                                | worker; editors/owners decide             | members                             |

A partial unique index keeps one _active_ node per (workspace, type, normalized name). Page
nodes use `"<normalized title> ~<page id>"` as their key, so two pages with the same title
stay distinct. RLS: members of the workspace read; only `devasya_worker` writes; the editor
policy on `kg_edges` / `kg_merge_candidates` allows exactly the status and decision columns.
Every query in the code also filters by `workspace_id`.

## Lifecycle

```
collab projection ──> outbox page.projection.updated ──> indexing worker
                                                     ├─ embed blocks (M3, unchanged)
                                                     └─ SAVEPOINT: update_page_graph(page)
page.index.requested (rebuild) / page.updated(title) / page.moved ──> forced re-extraction
page.archived ──> remove_pages(archived ids): evidence deleted, dependants retired
merge decision 'approved' ──> ARQ cron run_graph_merges (every minute, :07)
```

`update_page_graph` (`graph/store.py`):

1. Locks `kg_page_state`; skips when `extracted_version` equals the page version
   (`GREATEST(page_documents.version, page_index_status.projected_revision)`: the seeded
   evaluation corpus has projected revisions without a document version) unless forced.
2. Reads the blocks, the workspace's page titles (to resolve references) and up to 2,000
   known entity names (to link mentions across pages).
3. Extracts, optionally adds LLM relations, classifies the content type (when
   `devasya_api.knowledge.classifier.build_classifier` returns a classifier; the import is
   guarded and `None` skips it).
4. Deletes the page's evidence, resolves entities, upserts edges, inserts the new evidence.
5. Recomputes every node and edge whose evidence changed: weight = evidence count,
   confidence = noisy-or of evidence confidences (capped at 0.99). Structural evidence makes an
   edge `structural`/`confirmed`; otherwise it is `extracted`/`inferred`. A person's decision
   wins: `rejected` stays rejected; an edge a person confirmed becomes `basis = 'user'`.
6. Retires what has no evidence left: edges -> `deleted` (unless user-kept or rejected),
   nodes -> `deleted` (page nodes when the page is archived or gone), and edges that touch a
   retired node. Deleting a page cascades its evidence (FK); archiving is handled by the
   `page.archived` handler.

Graph work never fails indexing: an exception rolls back the SAVEPOINT and marks the page
`failed` with an error class (`kg_page_state.error_code`). Work per page is bounded:
`GRAPH_MAX_ENTITIES_PER_PAGE` (80) entities (highest confidence kept, `truncated` reported),
2,000 blocks, 20 evidence rows per item.

Merges (`run_merges`): edges of the duplicate are re-pointed to the kept node (triples that
already exist absorb the evidence; self loops are dropped; a person's decision is carried
over), evidence is re-pointed, the duplicate's names become aliases (`alias_keys`, so the
next extraction links to the kept node), the duplicate gets `status = 'merged'`,
`merged_into_id`, and other open candidates of the duplicate are dismissed.

## Extraction (`heuristic-v1`)

Deterministic, no model. Structural (basis `structural`, stored `confirmed`): the page node,
`child BELONGS_TO parent`, `page MENTIONS page` for links to another page of the workspace.
Extracted (basis `extracted`, stored `inferred`, per-block evidence):

| Source                                                                                                                                                                                          | Produces                                                                                                                                                           |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Tables with columns Name/Owner/Lead/Assignee/Attendees/Contact, Item/Task, Decision, Project, Company/Customer/Supplier, Source, Role                                                           | persons (role as summary), tasks, decisions, projects, organizations; `person OWNS task` (owner column), `task ASSIGNED_TO person`, `decision DECIDED_IN <source>` |
| Labelled values: "Product manager: X", "Attendees: A, B", "Owner: X", "Operations director: X"                                                                                                  | persons; relation to the page subject (OWNS, PARTICIPATED_IN, CREATED, ASSIGNED_TO, BELONGS_TO an organization)                                                    |
| Page title conventions: "Customer:/Supplier:/Competitor: X", "PRD:/Project: X", "Meeting notes: ...", "Postmortem: ...", "X robot: ...", "Warranty terms: X"                                    | the page subject (organization, project, event, product)                                                                                                           |
| Action-item sections and checklists                                                                                                                                                             | tasks; the leading person ("Ines Duarte drafts ...") -> `task ASSIGNED_TO person`; tasks of an event page `BELONGS_TO` it                                          |
| Decision sections, decision-log rows                                                                                                                                                            | decisions `DECIDED_IN` the meeting (or the referenced page: "ADR 014", "Product sync")                                                                             |
| Organization suffixes (Robotics, Freight, Systems, Inc., B.V., ...), "switch/move ... from A to B"                                                                                              | organizations / tools; `B SUPERSEDES A`                                                                                                                            |
| A software gazetteer (PostgreSQL, Redis, Kafka, NATS JetStream, ...), "in the X tool/pipeline"                                                                                                  | tools                                                                                                                                                              |
| "superseded by ADR 014", "replaces the 2023 policy"                                                                                                                                             | `page SUPERSEDES page` (reference resolved against page titles by ADR number, year and shared title words)                                                         |
| Verb patterns between two mentions in a sentence (owns, leads, assigned to, depends on, replaces / replaced by, created by, decided in, participated in, contradicts, belongs to, derived from) | the matching edge type, with type constraints (e.g. OWNS needs a person or organization source)                                                                    |
| Section headings (not generic ones)                                                                                                                                                             | topics                                                                                                                                                             |
| Every entity of the page                                                                                                                                                                        | `page MENTIONS entity`; decisions and tasks `RELATED_TO` the entities their text mentions                                                                          |

Persons are recognised by context (a person column, a role label, an attendee list, an action
item that starts with a name, "by <Name>") plus capitalization rules that accept particles
(de, van, al, bin, ...), hyphens, apostrophes and non-Latin letters. There is no first-name
gazetteer and no short-function-word stop list for capitalized words ("An", "Do", "Le" are
names in several languages), so names of every origin are handled the same way.

`GRAPH_EXTRACTOR=llm` (`extract.add_llm_relations`) asks the configured LLM for relations
between the already extracted entities: constant system prompt, entities and blocks in the
user message, blocks wrapped with `agents.prompts.wrap_untrusted`, flagged blocks never sent,
output validated with a pydantic schema; unknown entity ids, edge types or block labels are
dropped, confidence is capped at 0.8, at most 60 relations. Tested only with a labelled
scripted LLM.

### Untrusted content

Every block is screened with `devasya_api.safety.screen`. A flagged block is excluded from
extraction entirely (no entity, relation or link is created from it), and one
`security_events` row (`category = 'prompt_injection'`, `source = 'graph'`) is inserted by
the worker per newly extracted page version, with sanitized details (page id, number of
flagged blocks, categories; never text).

## Entity resolution (`graph/resolve.py`)

`normalize_name`: NFKC, case-folded, possessives and honorifics removed, punctuation to
spaces, organization legal suffixes dropped. Resolution of an extracted entity, same type
only:

1. exact normalized name or a known alias key -> that node (alias added);
2. candidates by `pg_trgm` (`normalized_name % name`, surname / first-name prefixes) and,
   when an embedder is configured, the five nearest name embeddings;
3. `score_match`: exact 1.0, alias 0.98, "M. Lindqvist" ~ "Marta Lindqvist" 0.93, a single
   name matching part of a full name 0.8, containment for organizations/projects/tools/
   products 0.8, otherwise trigram similarity (averaged with the embedding cosine when known);
4. `>= GRAPH_AUTO_MERGE_THRESHOLD` (0.92) -> link; `>= GRAPH_CANDIDATE_THRESHOLD` (0.75) ->
   new node + `kg_merge_candidates` row whose `reasons` hold the rule, the trigram and cosine
   values and a sentence for the reviewer; lower -> new node.

## Analytics (`graph/analytics.py`)

`GET /graph/insights` loads at most 3,000 active nodes and 15,000 inferred/confirmed edges
and computes in a worker thread with a 5 s deadline (`networkx`; see ADR 0010 for why):
PageRank and degree centrality, Louvain communities (seed 42), knowledge gaps (entities with

> = 3 mentions and no page of their own, projects without a person `OWNS`/`WORKS_ON`,
> decisions without `DECIDED_IN`), contradictions (`CONTRADICTS` edges, `SUPERSEDES` chains,
> an entity with several `OWNS` sources or a task `ASSIGNED_TO` several people) and related
> projects (Jaccard similarity of neighbourhoods).

`networkx` was added to `apps/api` (`uv add networkx`, plus `types-networkx` for mypy): pure
Python, BSD licensed, no native build, already a transitive dependency of torch in the
inference extra.

## API (`/api/v1/workspaces/{ws}/graph`)

As in the contract: `GET /stats`, `GET /nodes?q&type&limit&cursor` (keyset pagination on
mention count, id), `GET /nodes/{id}`, `GET /nodes/{id}/neighborhood?depth&limit&edge_status`,
`GET /edges/{id}`, `POST /edges/{id}/decision {confirm|reject}`, `GET /merge-candidates?status`,
`POST /merge-candidates/{id}/decision {approve|dismiss}` (409 when already decided),
`GET /insights`, `POST /query` (GraphRAG, see graphrag.md), `POST /rebuild` (owners: queues
`page.index.requested` with reason `rebuild` for up to 2,000 active pages; 202). Non-members
get 404, viewers 403 on decisions (RLS enforces the same).

## Agent and MCP tools (`tools/graph.py`)

`graph_search {query, depth<=2, limit<=20}` -> `{entities, facts, results}`; `results` has the
`search_workspace` result shape, so `agents.evidence.extract_evidence` turns graph evidence
into citable block evidence. `graph_neighbors {node_id, depth<=2}` -> `{node, nodes, facts}`.
Both are `read` tools for viewers and up, registered in `agents/tooling.py` and in the MCP
server's default registry.

## Operations

```sh
make graph-rebuild WORKSPACE=<uuid>        # re-extract (two passes), clean archived, run merges
cd apps/api && uv run python -m devasya_api.graph export --workspace <uuid> --out graph.json
cd apps/api && uv run python -m devasya_api.graph merge [--workspace <uuid>]
make graph-evaluate                        # extraction vs gold + fairness; writes the graph export
```

Export format (graph ML): `{"nodes": [{"id", "type", "name"}], "edges": [{"source",
"target", "type", "status", "confidence"}], "meta": {...}}`; only active nodes and
inferred/confirmed edges between them.

## Evaluation

Run `graph-extraction-20261222T181237Z-6db8ded` (`make graph-evaluate`, scratch database,
real worker code, bge-small name embeddings): gold annotations
`ml/evaluation/datasets/graph-gold/v1` (16 pages, 83 entities, 45 relations; MENTIONS,
RELATED_TO, topics and pages are not scored).

|                   | precision | recall | F1    |
| ----------------- | --------- | ------ | ----- |
| entities (micro)  | 0.987     | 0.904  | 0.943 |
| relations (micro) | 0.829     | 0.756  | 0.791 |

Per type: persons, organizations, decisions, events, projects, tools 1.00/1.00; tasks P 0.89;
products R 0.11 (only title conventions detect products, "Beacon" and most "Atlas" mentions
are missed); relations DECIDED_IN, SUPERSEDES, ASSIGNED_TO 1.00/1.00, PARTICIPATED_IN P 0.90,
OWNS R 0.80, BELONGS_TO P 0.25 / R 0.33, DEPENDS_ON and CREATED R 0 ("uses", "builds" are
not patterns).

**These scores are in-sample**: the patterns were written while reading these pages. On the
13 train-split pages (no gold) the extractor predicts 3 tasks and 18 topics and nothing else:
no false persons or organizations, and the products those pages mention are missed.

Person recall per name-origin group (`devasya_ml.fairness.counterfactual_texts`: person names
of the annotated pages swapped into each of six groups, 20 names per group): 1.00 for every
group, max gap 0.00. This only shows that the context patterns do not depend on the names in
these sentences; it says nothing about free-form text.

The export of the evaluation workspace (142 nodes, 199 edges, all inferred) is written to
`~/devasya-m6m8/graph-export/lumora-eval.json` for the link-prediction evaluation.

## Privacy

The graph holds names and short snippets copied from pages the member can already read, with
the same RLS visibility; it is deleted with the page (evidence cascade) and retired when the
page is archived. Logs and spans carry ids and counts only; reports carry metrics only.
Security events carry counts and categories, never text.

## Limits

- Migration 0007 grants the worker role `SELECT (parent_page_id)` on `pages` and
  `SELECT (properties, depth)` on `blocks` for parent edges, inline page links and nesting.
  The extractor still checks these privileges at runtime and skips the structural edges on a
  database without the grants.
- Product, `DEPENDS_ON` ("uses") and `CREATED` ("builds") recall is low; there is no coreference
  ("she", "the team").
- Analytics are computed on demand (no cache); very large graphs are truncated.
- Name embeddings use the configured embedder's `model_key`; changing the model leaves old
  vectors unused until re-extraction.
