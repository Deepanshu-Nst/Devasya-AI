# Privacy and governance (M8)

How Devasya limits, keeps and deletes data, and how models and datasets are traced.
Controls for AI behaviour are in [responsible-ai.md](responsible-ai.md); tenant isolation in
[rls-and-tenant-isolation.md](rls-and-tenant-isolation.md).

## Data minimization

| Data               | What is stored                                                                                                                              | What is never stored                                                                                           |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| Logs and traces    | Counts, latencies, ids, error classes                                                                                                       | Questions, answers, block text, tool arguments, secrets, driver error messages (they can embed parameters)     |
| `tool_invocations` | Tool name, permission, status, error code, argument summary (short scalars; long or content fields as length + sha256 prefix), result shape | Content fields (`text`, `content_markdown`, `operations`, ...) verbatim                                        |
| `security_events`  | Category, source, severity, detector, sanitized details (counts, flags, ids, short identifiers; at most 2 KB)                               | Content, snippets, queries, URLs, e-mail addresses, anything secret-looking (`safety.events.sanitize_details`) |
| `voice_sessions`   | Mode, providers, status, turn count, latency metrics                                                                                        | Audio (no binary columns; the runtime voice code never writes files; both are tested)                          |
| Evaluation reports | Aggregate metrics, synthetic case ids, model and dataset versions                                                                           | Workspace content; all evaluation data is synthetic                                                            |
| Agent runs         | Request, plan, events, subtasks (bounded JSON), results                                                                                     | Credentials (MCP secrets are Fernet-encrypted and never returned)                                              |

## Retention

`safety/retention.py: run_retention(ctx)` is an ARQ job for the outbox worker (registered
as a daily ARQ cron job at 03:17 in `workers/settings.py`). It runs as
`devasya_worker`, which may delete these tables and read only ids and timestamps
(migration 0007). Deletion is batched (1,000 rows per transaction).

| Table              | Age column                       | Setting                           | Default |
| ------------------ | -------------------------------- | --------------------------------- | ------- |
| `agent_run_events` | `created_at`                     | `RETENTION_AGENT_EVENTS_DAYS`     | 90      |
| `tool_invocations` | `created_at`                     | `RETENTION_TOOL_INVOCATIONS_DAYS` | 180     |
| `voice_sessions`   | `coalesce(ended_at, started_at)` | `RETENTION_VOICE_SESSIONS_DAYS`   | 30      |
| `security_events`  | `created_at`                     | `RETENTION_SECURITY_EVENTS_DAYS`  | 365     |

`0` keeps a table forever. Conversations and messages are deleted by their owner
(`DELETE /conversations/{id}`); pages are archived, not deleted, by the product.
Tests (`tests/integration/test_safety_db.py`) create old and fresh rows in their own
workspace and run the job restricted to those ids: expired rows go, fresh rows stay, and
`0` days deletes nothing.

## Deletion propagation

| Event                                                              | Effect                                                                                                                                                                                                                                                         | Verified by                                                                                                                                                          |
| ------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A block is removed from a page (collab projection)                 | `blocks` row deleted; `block_embeddings` cascade                                                                                                                                                                                                               | `test_removed_block_loses_its_embedding` (real indexing worker)                                                                                                      |
| A page row is deleted (workspace deletion or administrative purge) | `blocks`, `block_embeddings`, `kg_evidence`, `kg_page_state` cascade; `kg_nodes.page_id` set to NULL; the graph worker then retires nodes and edges without evidence (`status = 'deleted'`)                                                                    | Catalog check of the declared `ON DELETE` actions (`test_page_and_block_deletion_cascades_are_declared`); orphan retirement is the Graph workstream's code and tests |
| A workspace is deleted                                             | Every workspace-scoped table cascades (pages, graph, agent runs, tool invocations, voice sessions, security events)                                                                                                                                            | Catalog check, same test                                                                                                                                             |
| A page is archived (the product's "delete")                        | The page leaves the tree, search and Ask (every retrieval statement excludes archived pages). On `page.archived` the graph worker deletes the page's `kg_evidence` and retires nodes and edges left without evidence. Blocks and embeddings stay until a purge | `test_archived_page_loses_graph_evidence_and_orphans_retire` (real indexing and graph worker); existing search tests                                                 |
| A member is removed                                                | Immediately loses read access to blocks, graph nodes, edges and evidence, and to their own agent runs (RLS uses the _current_ membership)                                                                                                                      | `test_removed_member_loses_graph_and_agent_access`                                                                                                                   |

No application role can physically delete a page today (`devasya_app` has no `DELETE` on
`pages`). A purge feature would need an explicit grant and policy and is not part of M8.

Between the archive and the worker processing `page.archived` (normally seconds), graph
rows derived from the page remain visible to members.

## Model and dataset lineage

- Every artifact under `ml/artifacts/<task>/<version>/` has `artifact.json` (name, version,
  task, base model, dataset version, metrics, created time, git sha, sha256 of the weights)
  and `train_config.json`. `devasya_ml.registry` verifies the checksum; the API refuses an
  artifact whose checksum does not match and uses the base model.
- Vectors store the model key (`<name>@<version>` or `<hub name>@<revision>`), so vectors of
  different models never mix; switching models means re-indexing.
- Evaluation reports record the dataset name, version and content hash, model names and
  revisions, hardware, git sha and whether the tree was dirty.
- Datasets are versioned and hashed (`workspace-eval@1.0.0`, `security-injection@1.0.0`,
  `grounding@1.0.0`); all are synthetic and contain no personal data.
- The NLI claim checker loads `SAFETY_NLI_MODEL` from the Hugging Face cache; pin the revision
  through the cache (set `HF_HUB_OFFLINE=1` in production) because the setting has no
  revision field.

## Artifact handling

- `ml/artifacts/` is git-ignored; artifacts are copied to hosts out of band and verified on
  load. The dashboard (`/responsible-ai/models`) shows expected and actual checksums.
- Weights are never served by the API; only metadata is.
- Hugging Face downloads happen at setup time; at runtime `HF_HUB_OFFLINE=1` prevents
  unexpected network calls.

## Voice data

Audio frames live only in memory, bounded queues and the ASR provider call. PCM is framed in
an in-memory WAV buffer for hosted ASR requests and never written to disk. Transcripts become
Ask questions or delegate requests and follow the conversation and agent-run retention above.
Voice session metadata is kept for `RETENTION_VOICE_SESSIONS_DAYS` (30 by default). Hosted
providers (OpenAI-compatible) receive the audio under their own retention terms; local
providers keep it on the machine.

## Access to governance data

`security_events` is readable by workspace owners only (RLS). Members and workers may insert;
the worker may read only ids and timestamps (for retention). The Responsible AI routes answer
404 to everyone but owners.
