# M6–M8 integration contract

Shared decisions for M6 (multi-agent workflows, fine-tuned models), M7 (knowledge graph,
GraphRAG, graph ML) and M8 (responsible AI). Every workstream builds against this file. A
change to a section owned by another workstream is coordinated through the coordinator.

Migration `apps/api/migrations/versions/0007_knowledge_graph_multi_agent.py` (applied to
the dev database; backup `~/devasya-m6m8/backup/devasya-pre-0007.dump`). ORM mappings:
`devasya_api/db/models/graph.py` (+ `AgentRun.workflow`). Settings: `core/config.py`
sections "M6 multi-agent", "M6 fine-tuned model adapters", "M7 knowledge graph",
"M8 responsible AI". Router stubs `api/v1/graph.py` and `api/v1/responsible_ai.py` are
already included in `api/v1/router.py` (do not edit `router.py` or `config.py`; ask the
coordinator for a new setting).

## 0. Principles (all workstreams)

- No new database, graph database, vector store, queue or microservice. PostgreSQL tables
  with RLS, pgvector, ARQ workers, the existing LangGraph runtime.
- Untrusted content (blocks, tool output, MCP results, fetched text) is data, never
  instructions. It is wrapped with `agents.prompts.wrap_untrusted` (agents) or the Ask
  evidence escaping (`ask.prompt.escape`), and screened by `devasya_api.safety` (section 5).
- Extracted relationships are `inferred` until a structural fact or a user confirms them.
  Answers and UI must label inferred facts as inferred; they are never cited as sources. A
  citation always points to a workspace block (M3 citation shape).
- Workspace changes only through changesets (M4). No agent bypasses approval.
- Test doubles are labelled (`Scripted`, `Fake`, `hash`) and never reachable in production.
- Never print or log secrets, query text or block text (existing logging rules).

## 1. Workstreams and file ownership

| Workstream                           | Owns (create/modify)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ML (M6 DL, M7 graph ML, M8 fairness) | `ml/**` (new: `devasya_ml/registry.py`, `training/embeddings.py`, `training/classifier.py`, `classification/`, `graph/`, `fairness/`), `ml/training/*.json`, Makefile targets `embedding-train`, `classifier-train`, `classifier-evaluate`, `graph-ml-evaluate`, `fairness-evaluate`; API adapters `devasya_api/knowledge/providers.py` (artifact loading for reranker/embedder), new `devasya_api/knowledge/classifier.py`; docs `docs/architecture/model-training.md`, `model-registry.md`                                                                        |
| Graph (M7)                           | `devasya_api/graph/**`, `devasya_api/domain/graph.py`, `api/v1/graph.py`, `devasya_api/workers/graph_jobs.py` + registration in `workers/settings.py` / `workers/indexing.py`, `devasya_api/tools/graph.py` (+ registration in `tools/registry.py` builder / `agents/tooling.py` list only), Ask graph integration in `ask/pipeline.py`, `domain/ask.py`, retrieval fusion `retrieval/graph_fusion.py`, `devasya_api/evaluation/graph_eval.py`, Makefile `graph-rebuild`, `graph-evaluate`, `graphrag-evaluate`; docs `knowledge-graph.md`, `graphrag.md`, ADR 0010 |
| Agents (M6)                          | `devasya_api/agents/multi/**`, `agents/runtime.py` (graph selection by workflow), `agents/service.py`, `agents/store.py` (subtask persistence), `domain/agents.py`, `api/v1/agent_runs.py`, `agents/evaluation.py` (+ multi-agent tasks), `ml/evaluation/datasets/agent-tasks/agent-workflows-v1.jsonl`, Makefile `agent-workflows-evaluate`; docs `multi-agent-orchestration.md`, ADR 0011                                                                                                                                                                         |
| Responsible AI (M8)                  | `devasya_api/safety/**`, `api/v1/responsible_ai.py`, `domain/responsible_ai.py`, screening hooks in `ask/context.py`, `mcp/` client result path, `voice/` (none expected), retention job function in `safety/retention.py` (registration by coordinator), `devasya_api/evaluation/security_eval.py`, `grounding_eval.py`, datasets under `ml/evaluation/datasets/{security,grounding}/`, Makefile `security-evaluate`, `grounding-evaluate`; docs `responsible-ai.md`, `privacy-and-governance.md`, ADR 0012                                                        |
| Web (M6–M8 UI)                       | `apps/web/src/features/{graph,workflows,responsible-ai}/**`, edits in `features/delegate/**`, `features/ask/**`, `app/(app)/graph`, `app/(app)/responsible-ai`, shell navigation, `apps/web/e2e/{graph,workflows,responsible-ai,graph-ask}.spec.ts`                                                                                                                                                                                                                                                                                                                 |

Tests live with their workstream (`apps/api/tests/unit/test_<area>_*.py`,
`tests/integration/test_<area>_*.py`, `ml/tests/test_*.py`, web `*.test.ts(x)`). The
coordinator owns `tests/integration/test_role_audit.py`, `Makefile` `check`/`e2e`, CI,
milestone docs and the final report.

## 2. M6 multi-agent workflows (Agents)

`agent_runs.workflow` ∈ `delegate` (M4 single-agent graph, default, unchanged),
`research`, `plan_execute`, `maintenance`, `complex`.

API (`/api/v1/workspaces/{ws}/agent/runs`):

- `AgentRunCreate.workflow: Literal[...] = "delegate"` and `page_id: UUID | None`
  (maintenance: the page whose new content is processed; optional elsewhere). `page_id`
  is stored in `agent_runs.context` (`{"page_id": "..."}`, ≤ 2 KB, app-insertable, never
  updated). `AgentRun.context` is returned.
- `AgentRun.workflow` is returned. `AgentRunDetail.subtasks: list[AgentSubtaskView]`.
- `AgentSubtaskView`: `id, key, agent, title, depends_on, status, attempts, error_code,
output (sanitized, ≤ 64 KB), started_at, completed_at`.

Agents (each a typed node set inside one LangGraph `StateGraph`, compiled per run by the
existing `AgentRuntime`, same checkpointer, lease, meter and cancellation):

| Agent        | Responsibility                                                                                             | Tools (registry names)                                                                                                                          | Output model                                            |
| ------------ | ---------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| supervisor   | decompose the request into ≤ `MULTI_AGENT_MAX_SUBTASKS` typed subtasks with dependencies, route, aggregate | none (LLM only)                                                                                                                                 | `SupervisorPlan`                                        |
| research     | gather evidence                                                                                            | `search_workspace`, `get_page`, `get_page_blocks`, `get_citations`, `graph_search`, enabled external read tools                                 | `ResearchFindings` (facts with evidence refs, entities) |
| knowledge    | relate findings to existing pages, duplicates, conflicts, propose Living Page updates                      | `search_workspace`, `list_pages`, `get_page_blocks`, `graph_search`, `graph_neighbors`, `append_to_page`, `prepare_page_changes`, `create_page` | `KnowledgeReport`                                       |
| planning     | objective → bounded task plan with dependencies, blockers, missing info                                    | `search_workspace`, `graph_search`                                                                                                              | `TaskPlan`                                              |
| execution    | carry out approved-tool steps; workspace writes only as changesets                                         | registry tools allowed for the user's role (`origin="agent"`)                                                                                   | `ExecutionReport`                                       |
| verification | check claims against cited evidence, citation validity, completeness; request one retry                    | `get_citations`, `get_page_blocks` + deterministic checks                                                                                       | `VerificationReport` (`verdict: pass                    | revise | fail`, `unsupported_claims`, `confidence`) |

Subtasks are persisted in `agent_subtasks` (worker role). Independent subtasks run in
parallel (LangGraph `Send`), bounded by `MULTI_AGENT_MAX_PARALLEL`. New run event types:
`supervisor.plan`, `subtask.started`, `subtask.completed` (`{key, agent, status,
outcome}`), `verification.completed` (`{verdict, unsupported_claims, confidence}`),
`route` (`{from, to, reason}`). Existing event types keep their meaning.

## 3. M7 knowledge graph (Graph)

Tables `kg_nodes`, `kg_edges`, `kg_evidence`, `kg_page_state`, `kg_merge_candidates`
(see migration docstring). Node types: person, organization, project, document, page,
task, decision, event, concept, topic, tool, custom. Edge types (upper case): WORKS_ON,
CREATED, OWNS, BELONGS_TO, DEPENDS_ON, RELATED_TO, MENTIONS, DECIDED_IN, SUPERSEDES,
CONTRADICTS, DERIVED_FROM, ASSIGNED_TO, PARTICIPATED_IN. Edge `status`: inferred,
confirmed, rejected, deleted; `basis`: structural (from page structure/links, confirmed),
extracted (pattern/model/LLM, inferred), user (confirmed by a person).

Extraction runs in the indexing worker after a page's projection changes (incremental,
keyed by `kg_page_state.extracted_version` = `page_documents.version`). It calls the
content-type classifier adapter (section 4) when configured and stores the result in
`kg_page_state.content_type`.

Routes (`/api/v1/workspaces/{ws}/graph`, any member reads; editor/owner decides):

| Method | Path                              | Body / query                                    | Response                                                                                                          |
| ------ | --------------------------------- | ----------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| GET    | `/stats`                          |                                                 | `GraphStats` (counts by node type, edges by status, pages extracted/pending/failed, extractor and model versions) |
| GET    | `/nodes`                          | `q, type, limit≤100, cursor`                    | `Paginated[GraphNode]`                                                                                            |
| GET    | `/nodes/{id}`                     |                                                 | `GraphNodeDetail` (node, evidence with page title/route/snippet, degree, explanation)                             |
| GET    | `/nodes/{id}/neighborhood`        | `depth 1–2, limit≤GRAPH_MAX_NODES, edge_status` | `Subgraph {nodes, edges, truncated}`                                                                              |
| GET    | `/edges/{id}`                     |                                                 | `GraphEdgeDetail` (edge, evidence, explanation)                                                                   |
| POST   | `/edges/{id}/decision`            | `{decision: confirm                             | reject}`                                                                                                          | `GraphEdge` |
| GET    | `/merge-candidates`               | `status`                                        | list                                                                                                              |
| POST   | `/merge-candidates/{id}/decision` | `{decision: approve                             | dismiss}`                                                                                                         | candidate   |
| GET    | `/insights`                       |                                                 | `GraphInsights` (central entities, communities, knowledge gaps, contradictions, related projects)                 |
| POST   | `/query`                          | `{question, depth?, limit?}`                    | `GraphRetrieval` (linked entities, paths, facts with status/confidence, evidence blocks)                          |
| POST   | `/rebuild`                        | owner only                                      | 202                                                                                                               |

`GraphNode`: `id, type, custom_type, name, aliases, summary, confidence, mention_count,
page_id, extraction_method, model_version, created_at, updated_at`.
`GraphEdge`: `id, source_node_id, target_node_id, type, status, basis, confidence,
weight, extraction_method, model_version, decided_at`.

Ask: `AskRequest.use_graph: bool | None = None` (None → `GRAPH_RAG_ENABLED`). The JSON
response and the SSE stream add `graph` (`{entities: [...], facts: [{source, type, target,
status, confidence}]}`), an event emitted before tokens. Citations are unchanged (blocks).

Agent tools (read, `PermissionClass` of the existing workspace read tools): `graph_search`
`{query, depth≤2, limit≤20}` → `{entities, facts, results}` where `results` has the
`search_workspace` result shape so `agents.evidence.extract_evidence` turns them into
citable evidence; `graph_neighbors` `{node_id, depth≤2}`.

Graph export for graph ML (CLI `python -m devasya_api.graph export --workspace <id>`):
JSON `{"nodes": [{"id", "type", "name"}], "edges": [{"source", "target", "type",
"status", "confidence"}], "meta": {...}}`.

## 4. M6 models (ML)

Artifacts: `ml/artifacts/<task>/<version>/` (git-ignored) with `artifact.json`
(`ModelArtifact`, sha256 of weights) and `train_config.json`. Tasks: `reranking`,
`embeddings`, `classification`, `link_prediction`. `devasya_ml.registry` lists and
verifies artifacts (checksums) and is read by the API (`MODEL_REGISTRY_DIR`).

- Reranker: `RERANKER_ARTIFACT_DIR` loads a fine-tuned Cross-Encoder; checksum mismatch or
  load failure → warning + base model (`RERANKER_MODEL`), model key reports which.
- Embeddings: `EMBEDDING_ARTIFACT_DIR` loads a fine-tuned bi-encoder (384 dimensions); its
  `model_key` is `<name>@<version>` so vectors of different models never mix (re-index).
- Content-type classifier (`classification`): labels `decision, task_list, meeting_notes,
status_update, idea, reference, question, profile`. API adapter
  `devasya_api.knowledge.classifier.build_classifier(settings) -> ContentClassifier | None`
  with `async classify(texts) -> list[Prediction(label, confidence, scores)]`, `version`.
  `CLASSIFIER_ARTIFACT_DIR` unset → `None` (callers skip classification).

Report kinds added to `devasya_ml.evaluation.report.ReportKind`: `embedding_training`,
`classifier_training`, `classifier`, `link_prediction`, `fairness`, `graph_extraction`,
`graphrag`, `agent_workflows`, `security`, `grounding`. Kind-specific results go in
`EvaluationReport.details` (JSON). Reports go to
`ml/evaluation/reports/<kind>-<UTC>-<sha>/report.json` (use `-` in the directory name) (+ `report.md`).

## 5. M8 responsible AI (Responsible AI)

`devasya_api.safety`:

- `screen(text) -> ScreenResult(flagged: bool, score: float, categories: list[str],
spans: list[tuple[int, int]], detector: str)`; deterministic, no network.
- `neutralize(text, result, action) -> str` (redact detected instruction spans when
  `SAFETY_INJECTION_ACTION=redact`).
- `async record_security_event(session, *, workspace_id, user_id, category, source,
severity, detector, details, run_id=None)`: inserts into `security_events` within the
  caller's tenant transaction (app) or worker session; details are sanitized (no content).
- `safety.grounding`: `split_claims(answer)`, `check_claims(answer, evidence: {label:
text}, checker=None) -> GroundingReport(claims: [ClaimCheck(text, cited_refs, supported,
score, method, missing_refs)], unsupported, uncited, invalid_refs)`. `LexicalChecker` is
  the default; RAI adds `build_claim_checker(settings)` with an NLI Cross-Encoder
  (`SAFETY_CLAIM_CHECKER=nli`, `SAFETY_NLI_MODEL`). The verification agent uses it.
- The initial `safety/injection.py` and `safety/grounding.py` exist (coordinator); RAI owns
  and extends them but keeps these signatures.
- Used by: Ask evidence (`ask/context.py`), agent observations (Agents call
  `safety.screen`/`neutralize` before `wrap_untrusted`), MCP client tool results, graph
  extraction (instructions are never turned into entities).

Routes (`/api/v1/workspaces/{ws}/responsible-ai`, owners only, 404 for others):
`GET /overview` (security events by category/source over 30 days; agent run outcomes and
verification verdicts; Ask abstention counts; graph inferred vs confirmed edges; retention
settings), `GET /security-events?category&limit`, `GET /models` (registry artifacts:
task, name, version, base model, dataset version, metrics, sha256, loaded/active state),
`GET /evaluations` (latest report summary per kind from `EVAL_REPORTS_DIR`, synthetic
datasets only, with run id, dataset, git sha, created_at). Every number comes from stored
rows or report files; empty states when nothing exists.

Retention: `safety/retention.py: async def run_retention(ctx)` deletes rows older than the
`RETENTION_*_DAYS` settings (0 = keep) through the worker role; the coordinator registers
it as an ARQ cron job. Raw audio is never stored (M5).

## 6. Web (Web)

- `/delegate`: workflow picker (Delegate, Research, Plan & execute, Maintenance,
  Complex); run detail shows subtasks by agent with dependencies, status, tool calls,
  verification verdict and the final cited answer; cancel.
- `/graph`: search, type filter, ego-network view (depth 1–2, bounded), entity panel with
  evidence links to pages, edge panel with confirm/reject (editors), inferred vs confirmed
  styling, insights tab, merge candidates.
- `/ask`: "Use knowledge graph" toggle; graph facts panel labelled "inferred" /
  "confirmed".
- `/responsible-ai` (owners): overview metrics, security events, models, evaluations,
  known limitations.
- No fake progress or metrics; loading, empty and error states.
