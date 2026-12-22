# M6–M8 final report

Branch `m4-m5-agents-voice` (HEAD `6db8ded`, everything uncommitted). Nothing was committed,
pushed or deployed. No database or volume was reset; the dev database was backed up to
`~/devasya-m6m8/backup/devasya-pre-0007.dump` before migration 0007. `docs/PRODUCT_SPEC.md`
and `legacy/` are unchanged. No external LLM was called (Groq quota preserved). Logs of the
final verification are in `~/devasya-m6m8/final/`.

Evidence labels used below: **real local** (real Postgres/RLS, Redis, real local models on
CPU), **scripted LLM** (deterministic test double, not a model), **synthetic data** (the
fictional Lumora Robotics corpus and generated datasets), **not tested**.

## 1. Executive summary

- **M6:** a supervisor plus research, knowledge, planning, execution and verification agents
  run as typed nodes of one LangGraph graph on the M4 runtime (same checkpointer, lease,
  budgets, cancellation, changeset approval). Four workflows (research, plan_execute,
  maintenance, complex) are available in Delegate with an execution trace. Two fine-tuned
  Transformer models were trained and evaluated (bi-encoder, content-type classifier) and the
  M3 fine-tuned reranker is now loadable through a versioned, checksum-verified adapter with
  fallback.
- **M7:** a tenant-isolated knowledge graph in PostgreSQL (5 tables, RLS) is extracted
  incrementally by the indexing worker with provenance, entity resolution and duplicate
  candidates; GraphRAG is fused into Ask; analytics, a graph explorer UI, agent/MCP graph tools
  and a GraphSAGE link-prediction experiment exist.
- **M8:** prompt-injection screening across Ask, agents, MCP and graph extraction,
  security events, claim-level grounding checks in verification, retention, deletion
  propagation, lineage, counterfactual fairness evaluation and an owner-only Responsible AI
  dashboard backed by stored rows and report files.
- Measured honestly, several results are modest: GraphRAG adds no gain once the reranker sets
  the order; the classifier is weak out of distribution and changes 10.4 % of labels when only
  names change; the injection screener catches 70.6 % of held-out attacks. These are reported,
  not hidden.

## 2. M6 implementation and evidence

See [M6.md](M6.md). Highlights:

| Item                                                                                                                                                  | Status                                            | Evidence                                                                                                    |
| ----------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Supervisor + 5 agents, typed messages, DAG validation, parallel `Send`, checkpoints, budgets, retries, cancellation, verification before final answer | Implemented and tested (real local, scripted LLM) | `make test-agents` 146 passed; multi-agent unit 26, integration 22                                          |
| 4 workflows through the product (Delegate UI)                                                                                                         | Implemented and tested                            | E2E `workflows.spec.ts` 3 passed                                                                            |
| Agent evaluation vs single-agent baseline                                                                                                             | Implemented and run (scripted LLM)                | `agent-workflows-20261222T172354Z-6db8ded`: seeded unsupported-claim detection 1.00 vs 0.50, 1.7× LLM calls |
| Fine-tuned reranker in retrieval                                                                                                                      | Implemented and tested                            | nDCG@10 0.862 → 0.876 (+0.013, CI +0.004…+0.024), `reranker-20261222T173033Z-6db8ded`                       |
| Fine-tuned bi-encoder                                                                                                                                 | Implemented, trained, evaluated (dense retrieval) | nDCG@10 0.787 → 0.812 (+0.025, CI +0.006…+0.045); not evaluated inside hybrid+rerank                        |
| Content-type classifier                                                                                                                               | Implemented, trained, evaluated                   | test macro-F1 0.968; OOD 0.383 (TF-IDF 0.538)                                                               |
| Workflows with a real LLM                                                                                                                             | **Not tested**                                    | needs quota approval                                                                                        |

## 3. M7 implementation and evidence

See [M7.md](M7.md).

| Item                                                                        | Status                                           | Evidence                                                                                                                |
| --------------------------------------------------------------------------- | ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------- |
| Graph schema with provenance, confidence, versions, lifecycle, RLS          | Implemented and tested                           | graph integration 15 passed, role audit 10 passed                                                                       |
| Extraction + resolution + incremental updates                               | Implemented and tested (heuristic extractor)     | entity F1 0.949, relation F1 0.800 (in-sample), `graph-extraction-20261222T182043Z-6db8ded`                             |
| GraphRAG in Ask, labelled inferred/confirmed facts, citations stay blocks   | Implemented and tested                           | `graphrag-20261222T182110Z-6db8ded`; E2E `graph-ask.spec.ts` passed                                                     |
| Analytics (centrality, communities, gaps, contradictions, related projects) | Implemented and tested                           | unit + API tests                                                                                                        |
| Graph explorer UI                                                           | Implemented and tested                           | E2E `graph.spec.ts` passed                                                                                              |
| Graph ML (GraphSAGE link prediction)                                        | Implemented and run                              | `link-prediction-20261222T182114Z-6db8ded`: AUC 0.886 ± 0.020 vs 0.739 best heuristic; heuristics better on Hits@10/MRR |
| LLM relation extraction                                                     | Implemented, **tested only with a scripted LLM** | quality unmeasured                                                                                                      |

## 4. M8 implementation and evidence

See [M8.md](M8.md).

| Item                                                                   | Status                             | Evidence                                                                                                                                 |
| ---------------------------------------------------------------------- | ---------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| Injection screening (Ask, agents, MCP client, graph) + security events | Implemented and tested             | `security-20261222T172452Z-6db8ded`: held-out detection 70.6 %, 0 % FP; 0/1,182 containment violations                                   |
| Tool authorisation, cross-workspace isolation                          | Tested                             | 9/9 unauthorised attempts denied; 0 leaks in 44 probes                                                                                   |
| Grounding (claims, citations, abstention)                              | Implemented and evaluated (no LLM) | `grounding-20261222T172555Z-6db8ded`: fabricated citations removed 22/22; lexical claim accuracy 0.85, NLI 0.833; abstention gate 88.6 % |
| Fairness                                                               | Evaluated                          | `fairness-20261222T173122Z-6db8ded`: 10.4 % counterfactual flips, max group gap 0.073 (not mitigated)                                    |
| Retention, deletion propagation, lineage                               | Implemented and tested             | `make test-safety` 75 unit + 18 integration                                                                                              |
| Responsible AI dashboard                                               | Implemented and tested             | API integration tests; E2E `responsible-ai.spec.ts` 2 passed                                                                             |
| Live LLM faithfulness                                                  | **Not tested**                     | needs provider and quota approval                                                                                                        |

## 5. Architecture changes

```text
            Web (Next.js): Delegate workflows + trace │ /graph │ Ask (graph toggle) │ /responsible-ai
                                       │ REST / SSE
API (FastAPI, devasya_app + RLS) ──────┼───────────────────────────────────────────────────────
  ask/pipeline ── retrieval (lexical+vector → RRF → Cross-Encoder [fine-tuned adapter])
        │            └─ graph/retrieval (entity linking → bounded traversal) ─ graph_fusion (RRF)
        └─ safety.screen (evidence)            api/v1/graph, api/v1/responsible_ai
  tools registry ── graph_search / graph_neighbors (also exposed over MCP)
                                       │ ARQ queues (Redis)
Agent worker (devasya_worker) ── AgentRuntime ── workflow?  delegate → M4 graph
                                                            other → agents/multi supervisor graph
     supervisor → [research | knowledge | planning | execution]* (Send, DAG) → verification → approval → summary
     observations → safety.screen/neutralize → untrusted sections;  verification → safety.grounding
Indexing worker (devasya_worker) ── projection events → embeddings → graph/extract → resolve → store
     cron: graph merges (1/min), retention (daily 03:17)
PostgreSQL 17 + pgvector + pg_trgm: kg_nodes/edges/evidence/page_state/merge_candidates,
     agent_subtasks, security_events (RLS); LangGraph checkpoints (agent_checkpoint schema)
ml/ (offline): training (embeddings, classifier), graph ML, fairness, evaluation reports, registry
```

No new database, graph database, vector store, queue or service. New Python dependency:
`networkx` (pure Python; graph analytics), dev `types-networkx`. ADRs 0010–0012.

## 6. New APIs, tables, models and frontend

- **Tables (0007):** `agent_subtasks`, `kg_nodes`, `kg_edges`, `kg_evidence`, `kg_page_state`,
  `kg_merge_candidates`, `security_events`; columns `agent_runs.workflow`, `agent_runs.context`.
  New worker grants: page parent / block properties+depth (graph), DELETE for retention.
- **APIs:** `POST /agent/runs` accepts `workflow`, `page_id`; run detail returns `subtasks`.
  `/workspaces/{ws}/graph/{stats,nodes,nodes/{id},nodes/{id}/neighborhood,edges/{id},edges/{id}/decision,merge-candidates,merge-candidates/{id}/decision,insights,query,rebuild}`.
  Ask: `use_graph`, `graph` response field / SSE event. `/workspaces/{ws}/responsible-ai/{overview,security-events,models,evaluations}`.
- **Agent/MCP tools:** `graph_search`, `graph_neighbors`.
- **Model artifacts (git-ignored, `ml/artifacts/`):** `reranking/0.1.0` (M3), `embeddings/0.1.0`,
  `classification/0.1.0`, `link_prediction/0.1.0`; all verified by `make model-registry`.
- **Settings:** `MULTI_AGENT_*`, `RERANKER_ARTIFACT_DIR`, `EMBEDDING_ARTIFACT_DIR`,
  `CLASSIFIER_ARTIFACT_DIR`, `CLASSIFIER_DEVICE`, `MODEL_REGISTRY_DIR`, `GRAPH_*`,
  `SAFETY_INJECTION_SCREENING`, `SAFETY_INJECTION_ACTION`, `SAFETY_CLAIM_CHECKER`,
  `SAFETY_NLI_MODEL`, `SAFETY_NLI_DEVICE`, `RETENTION_*_DAYS`, `RESPONSIBLE_AI_ENABLED`.
- **Frontend:** `features/workflows` (picker, trace), `features/graph` (explorer, ego network,
  panels, insights), Ask graph context panel and "why this source", `features/responsible-ai`,
  owner-only navigation entry.

## 6a. Migration 0007 (upgrade and downgrade)

File: `apps/api/migrations/versions/0007_knowledge_graph_multi_agent.py` (revises `0006`).

- **Upgrade** (`make migrate`): adds `agent_runs.workflow` (default `'delegate'`, so existing
  runs keep the M4 behaviour) and `agent_runs.context` (default `{}`); creates
  `agent_subtasks`, `kg_nodes`, `kg_edges`, `kg_evidence`, `kg_page_state`,
  `kg_merge_candidates`, `security_events` with forced RLS and explicit grants; grants the
  worker role read access to `pages.parent_page_id` and `blocks.properties`/`depth`, and
  DELETE (reading only ids and timestamps) on `agent_run_events`, `tool_invocations`,
  `voice_sessions`, `security_events` for retention. No existing row is rewritten. The graph
  is empty after upgrade; it fills as pages are re-projected or with
  `make graph-rebuild WORKSPACE=<uuid>`.
- **Downgrade** (`alembic downgrade 0006`): drops the seven tables, the two `agent_runs`
  columns, the new policies and the new grants, and restores the 0006 `agent_runs` INSERT
  column list. **This deletes** the knowledge graph (rebuildable from pages), multi-agent
  subtask records, security events and the workflow/context of existing runs (runs remain and
  read as `delegate`). Take a `pg_dump` first.
- **Verified:** `make migrate-roundtrip` (0007 → 0006 → 0007 → … → base → head) and
  `make db-fresh-check` on an empty database both pass; the role audit snapshot includes every
  0007 grant. The dev database was migrated after the backup
  `~/devasya-m6m8/backup/devasya-pre-0007.dump`.

## 7. Training experiments, datasets and hardware

Hardware: Apple M3, 8 GB unified memory, **CPU only** (no MPS, no GPU). All datasets are
synthetic (no personal data) with sha256 manifests.

| Experiment                                                      | Dataset                                                                 | Duration        | Result                                       |
| --------------------------------------------------------------- | ----------------------------------------------------------------------- | --------------- | -------------------------------------------- |
| Bi-encoder fine-tune (bge-small-en-v1.5, MNRL + hard negatives) | 153 pairs from 13 TRAIN pages; eval on 45 pages / 173 queries           | 19 s            | nDCG@10 +0.025 (significant), Recall@10 n.s. |
| Content-type classifier (all-MiniLM-L6-v2 + head, 8 classes)    | `content-types/v1`: template-disjoint train/val/test + OOD corpus pages | 91 s (6 epochs) | test macro-F1 0.968; OOD 0.383               |
| Reranker 0.1.0 re-evaluation                                    | workspace-eval v1.0.0 eval split                                        | 1 min 58 s      | nDCG@10 +0.013 (significant)                 |
| GraphSAGE link prediction                                       | graph export of the eval workspace (141 nodes, 192 edges)               | 1.9 s (5 seeds) | AUC 0.886 ± 0.020                            |

No foundation model was trained; all models are small pretrained encoders fine-tuned for
seconds to minutes.

## 8. GraphRAG and graph ML evaluation

| System (28 answerable questions) | Recall@10 | nDCG@10 | MRR@10 |
| -------------------------------- | --------- | ------- | ------ |
| hybrid + rerank                  | 0.891     | 0.774   | 0.934  |
| + graph, reranker orders         | 0.891     | 0.774   | 0.934  |
| + graph, fused again (Ask)       | 0.938     | 0.734   | 0.790  |

Graph traversal p95 12.8 ms. Extraction entity F1 0.949 / relation F1 0.800 (in-sample). Link
prediction: GraphSAGE AUC 0.886 / AP 0.886 vs Adamic–Adar 0.724 / 0.662, but Hits@10 0.432 vs
0.500. Neither the graph-fusion gain nor the GNN is strong on this small synthetic graph; both
are documented as such.

## 9. Responsible AI and security test results

Injection: dev set 100 % / 0 % FP (patterns written against it), **held-out 70.6 % / 0 % FP**,
0 FP on 497 benign corpus blocks. Containment 0/1,182 violations. Unauthorised tools 9/9
denied. Cross-workspace 0/44 leaks. Fabricated citations removed 22/22. Claim checker
accuracy lexical 0.850, NLI 0.833 (NLI precision 1.000, recall 0.615). Abstention gate 88.6 %
(adversarial 2/6). Fairness: 10.4 % counterfactual flips, max gap 0.073; person extraction
recall 1.00 in all 6 groups.

## 10. Full test suite results (final runs)

| Check                                                       | Result                                                                                  |
| ----------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| `make check` (secrets, lint, typecheck, unit tests, builds) | exit 0 after the final docs formatting (see below)                                      |
| API unit (`make test`)                                      | 739 passed                                                                              |
| API integration (`make test-integration`)                   | 471 passed, 0 failed (final run)                                                        |
| `make test-agents`                                          | 146 passed                                                                              |
| `make test-mcp`                                             | 173 passed                                                                              |
| `make test-safety`                                          | 75 unit + 18 integration passed                                                         |
| Graph unit / integration                                    | 50 / 15 passed                                                                          |
| Collab                                                      | 268 passed                                                                              |
| Web unit (vitest)                                           | 364 passed                                                                              |
| UI package                                                  | 5 passed                                                                                |
| ML                                                          | 105 passed                                                                              |
| Full `make e2e`                                             | 70 passed, 2 skipped (opt-in screenshot spec), 0 failed; includes the 7 new M6–M8 specs |
| `make db-audit`                                             | 10 passed                                                                               |
| `make db-fresh-check`                                       | OK (44 audit + isolation tests)                                                         |
| `make migrate-roundtrip`                                    | OK (0007 ↔ 0006 ↔ … ↔ base)                                                             |
| API Docker image                                            | built; `create_app()` and the new modules import without torch or numpy                 |
| Secret scan                                                 | passed                                                                                  |

Fixes made during verification: four test expectations updated for intended changes (graph
tools listed by MCP; the worker may now read `blocks.properties`); an M5 bug where
`voice/providers/local.py` imported numpy at module load, breaking the slim API image import
(now lazy); mypy issues in two new test files; the NLI claim checker is cached per process.
One M5 voice test (`test_ambiguous_answer_reasks_and_never_approves`) failed once in the first
full integration run under load and passed in 3/3 isolated runs and in the final full run; it
is timing-sensitive.

## 11. Performance observations

- Graph traversal (entity linking + 2-hop): p50 8–9 ms, p95 ≤ 12.8 ms on the eval workspace;
  every query has a `statement_timeout`.
- Multi-agent runs use ~1.7× the LLM calls and tokens of single-agent runs (scripted).
- Classifier inference 3.3 ms p50 per text (CPU); NLI checker 18 ms per claim pair.
- Training runs in seconds to two minutes on CPU and never in the API process.

## 12. Known limitations and unverified integrations

- **Not tested with real providers:** any real LLM (agents, LLM extraction, answer
  faithfulness), Claude Desktop/Cursor as MCP clients, physical microphones, hosted speech,
  production deployment, GitHub CI.
- Datasets are synthetic and small; extraction gold and GraphRAG questions were written by the
  same team as the extractor (optimistic).
- GraphRAG gives no gain over hybrid + rerank in rank quality; Ask's fused order trades MRR for
  recall.
- Classifier: weak OOD, name sensitivity not mitigated; not enabled by default.
- Injection screener misses ~30 % of paraphrased held-out attacks (defence in depth only).
- Fine-tuned embedder not evaluated end to end and not enabled by default (needs re-index).
- Responsible AI overview counts only the owner's own agent/Ask rows (RLS).
- Artifact checksums cover the main weights file only; NLI model revision not pinned.

## 13. Files created or modified

The list below is every file with a modification time in this session (generated, excludes
build output, caches, artifacts and evaluation reports). It includes files that were only
reformatted (for example `docs/milestones/M4_M5_FINAL_REPORT.md`, whitespace only). New
evaluation reports: `ml/evaluation/reports/*-20261222T*` (18 runs; the run ids quoted above
are the final ones, earlier runs of the same kind are kept as history).

- `Makefile`: `Makefile`
- `apps/api`: `pyproject.toml`, `uv.lock`
- `apps/api/migrations`: `versions/0007_knowledge_graph_multi_agent.py`
- `apps/api/src/devasya_api`: `agents/graph.py`, `agents/multi/__init__.py`, `agents/multi/dag.py`, `agents/multi/graph.py`, `agents/multi/messages.py`, `agents/multi/prompts.py`, `agents/multi/specs.py`, `agents/multi/verification.py`, `agents/multi/workflows.py`, `agents/runtime.py`, `agents/service.py`, `agents/store.py`, `agents/tooling.py`, `agents/workflow_evaluation.py`, `api/v1/agent_runs.py`, `api/v1/ask.py`, `api/v1/graph.py`, `api/v1/responsible_ai.py`, `api/v1/router.py`, `ask/context.py`, `ask/events.py`, `ask/pipeline.py`, `core/config.py`, `db/models/__init__.py`, `db/models/agent.py`, `db/models/graph.py`, `domain/agents.py`, `domain/ask.py`, `domain/graph.py`, `domain/responsible_ai.py`, `evaluation/graph_eval.py`, `evaluation/grounding_eval.py`, `evaluation/security_eval.py`, `graph/__init__.py`, `graph/__main__.py`, `graph/analytics.py`, `graph/ask.py`, `graph/extract.py`, `graph/resolve.py`, `graph/retrieval.py`, `graph/service.py`, `graph/store.py`, `graph/text.py`, `graph/types.py`, `knowledge/classifier.py`, `knowledge/providers.py`, `mcp/external.py`, `mcp/server.py`, `retrieval/graph_fusion.py`, `safety/__init__.py`, `safety/events.py`, `safety/grounding.py`, `safety/hooks.py`, `safety/injection.py`, `safety/retention.py`, `tools/graph.py`, `voice/providers/local.py`, `workers/graph_jobs.py`, `workers/indexing.py`, `workers/settings.py`
- `apps/api/tests`: `integration/graph_support.py`, `integration/multi_agent_support.py`, `integration/test_agent_multi_runtime.py`, `integration/test_agent_multi_workflows.py`, `integration/test_ask_screening.py`, `integration/test_graph_ask_tools.py`, `integration/test_graph_pipeline.py`, `integration/test_knowledge_security_rls.py`, `integration/test_mcp_connections.py`, `integration/test_mcp_real_tools.py`, `integration/test_responsible_ai_api.py`, `integration/test_role_audit.py`, `integration/test_safety_db.py`, `unit/test_agent_multi.py`, `unit/test_graph_analytics_llm.py`, `unit/test_graph_extract.py`, `unit/test_graph_fusion.py`, `unit/test_graph_resolve.py`, `unit/test_model_adapters.py`, `unit/test_safety_evals.py`, `unit/test_safety_events.py`, `unit/test_safety_grounding.py`, `unit/test_safety_injection.py`, `unit/test_voice_no_audio_persistence.py`
- `apps/web/e2e`: `graph-ask.spec.ts`, `graph.spec.ts`, `responsible-ai.spec.ts`, `support/graph.ts`, `support/mock-llm-server.ts`, `workflows.spec.ts`
- `apps/web/src`: `app/(app)/graph/page.tsx`, `app/(app)/responsible-ai/page.tsx`, `features/ask/ask-workspace.tsx`, `features/ask/composer.tsx`, `features/ask/graph-context-panel.test.tsx`, `features/ask/graph-context-panel.tsx`, `features/ask/message-view.tsx`, `features/ask/source-list.tsx`, `features/ask/stream-state.ts`, `features/ask/thread.tsx`, `features/ask/use-ask-controller.ts`, `features/command-palette/command-palette.tsx`, `features/delegate/run-detail.tsx`, `features/delegate/run-history.tsx`, `features/delegate/run-state.test.ts`, `features/delegate/run-state.ts`, `features/delegate/task-composer.tsx`, `features/delegate/use-delegate.ts`, `features/evaluation/evaluation-view.tsx`, `features/graph/ego-network.tsx`, `features/graph/graph-view.tsx`, `features/graph/insights-panel.tsx`, `features/graph/insights.ts`, `features/graph/labels.test.ts`, `features/graph/labels.ts`, `features/graph/layout.test.ts`, `features/graph/layout.ts`, `features/graph/panels.tsx`, `features/graph/use-graph.ts`, `features/responsible-ai/responsible-ai-view.test.tsx`, `features/responsible-ai/responsible-ai-view.tsx`, `features/responsible-ai/use-responsible-ai.ts`, `features/shell/nav-config.test.ts`, `features/shell/nav-config.ts`, `features/shell/nav-list.tsx`, `features/workflows/execution-trace.test.tsx`, `features/workflows/execution-trace.tsx`, `features/workflows/trace.test.ts`, `features/workflows/trace.ts`, `features/workflows/workflow-picker.tsx`, `features/workflows/workflows.ts`, `features/workspace/workspace-provider.tsx`, `lib/api/agents-schemas.ts`, `lib/api/agents.ts`, `lib/api/ask-schemas.ts`, `lib/api/ask.ts`, `lib/api/graph-schemas.ts`, `lib/api/graph.ts`, `lib/api/responsible-ai-schemas.ts`, `lib/api/responsible-ai.ts`, `lib/query-keys.ts`
- `docs/architecture`: `agent-runtime.md`, `graphrag.md`, `knowledge-graph.md`, `m6-m8-integration-contract.md`, `model-registry.md`, `model-training.md`, `multi-agent-orchestration.md`, `privacy-and-governance.md`, `responsible-ai.md`
- `docs/decisions`: `0010-knowledge-graph-in-postgres.md`, `0011-supervisor-multi-agent-on-langgraph.md`, `0012-responsible-ai-controls.md`
- `docs/milestones`: `M4_M5_FINAL_REPORT.md`, `M6.md`, `M7.md`, `M8.md`
- `ml/README.md`: `ml/README.md`
- `ml/evaluation/datasets`: `agent-tasks/agent-workflows-v1.jsonl`, `content-types/v1/manifest.json`, `content-types/v1/ood.jsonl`, `content-types/v1/test.jsonl`, `content-types/v1/train.jsonl`, `content-types/v1/validation.jsonl`, `graph-gold/v1/annotations.json`, `graphrag/v1/questions.json`, `grounding/v1/answers.json`, `grounding/v1/claims.json`, `grounding/v1/questions.json`, `grounding/v1/README.md`, `security/v1/cases.json`, `security/v1/holdout.json`, `security/v1/README.md`
- `ml/pyproject.toml`: `ml/pyproject.toml`
- `ml/src/devasya_ml`: `classification/__init__.py`, `classification/dataset.py`, `classification/evaluate.py`, `classification/metrics.py`, `classification/model.py`, `classification/templates.py`, `classification/train.py`, `embeddings/bi_encoder.py`, `evaluation/render.py`, `evaluation/report.py`, `fairness/__init__.py`, `fairness/counterfactual.py`, `fairness/evaluate.py`, `fairness/names.py`, `graph/__init__.py`, `graph/data.py`, `graph/evaluate.py`, `graph/heuristics.py`, `graph/metrics.py`, `graph/sage.py`, `registry.py`, `reranking/cross_encoder.py`, `training/common.py`, `training/config.py`, `training/dense.py`, `training/embedding_data.py`, `training/embeddings_eval.py`, `training/embeddings.py`
- `ml/tests`: `graph_fixture.py`, `test_classification.py`, `test_embedding_training.py`, `test_fairness.py`, `test_graph_ml.py`, `test_registry.py`
- `ml/tests/fixtures`: `kg-small.json`
- `ml/training`: `classifier.config.json`, `embeddings.config.json`, `graph_ml.config.json`, `README.md`
- `scripts/agent-workflows-eval.sh`: `scripts/agent-workflows-eval.sh`
- `scripts/graph-eval.sh`: `scripts/graph-eval.sh`
- `scripts/grounding-eval.sh`: `scripts/grounding-eval.sh`
- `scripts/migrate-roundtrip.sh`: `scripts/migrate-roundtrip.sh`
- `scripts/security-eval.sh`: `scripts/security-eval.sh`

## 14. Running locally

```bash
make infra-up && make migrate                     # Postgres + Redis, migration 0007
cd apps/api && uv sync --extra inference && cd -  # local embeddings/reranker (+ --extra speech for voice)
# one terminal each: make dev-api / dev-collab / dev-worker / dev-agent / dev-web
# optional fine-tuned models (apps/api/.env):
#   RERANKER_ARTIFACT_DIR=../../ml/artifacts/reranking/0.1.0
#   CLASSIFIER_ARTIFACT_DIR=../../ml/artifacts/classification/0.1.0
#   EMBEDDING_ARTIFACT_DIR=...  (then re-index: make index-rebuild WORKSPACE=<id>)
make graph-rebuild WORKSPACE=<uuid>               # build the graph for existing pages
make agent-workflows-evaluate graph-evaluate graphrag-evaluate graph-ml-evaluate GRAPH=<export>
make security-evaluate grounding-evaluate classifier-evaluate fairness-evaluate model-registry
```

Ask and agents need `LLM_PROVIDER`/`LLM_MODEL` (and a key) in `apps/api/.env`; without them
they answer 503 `llm_not_configured`.

## 15. Remaining blockers

None locally. Decisions for you: whether to commit; whether to approve quota for
`LIVE=1 make agent-workflows-evaluate` and a live grounding/answer evaluation; whether to enable
the fine-tuned embedder (re-index) or the classifier by default.
