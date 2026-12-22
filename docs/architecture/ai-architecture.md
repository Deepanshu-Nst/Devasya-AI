# AI architecture

Status: M1 defines interfaces in `apps/api/src/devasya_api/{agents,retrieval,llm,mcp}`.
No model, agent or retrieval logic runs yet, and no SDK for these is installed.

## Non-negotiable rule: AI writes are changesets

The AI never writes user data directly. Every AI-originated modification is a
**changeset**:

1. An agent or background job produces a `Changeset` of `ProposedChange` operations
   (create page, update block, set property, link entity...). Each operation stores the
   forward operation and the inverse needed to undo it.
2. The changeset is persisted with status `proposed` and shown as a diff in the UI.
3. The user approves or rejects it, either whole or per operation.
4. Approved operations are applied in one transaction; status becomes `applied`, and an
   outbox event is written in the same transaction.
5. Undo applies the inverse operations and sets status `reverted`. If the target changed
   since application, undo surfaces a conflict instead of overwriting.

Pydantic models for these states exist in M1 (`devasya_api.agents`). Tables arrive with
the agent milestone (M4).

## Agent execution model (M4)

- **Runtime:** LangGraph state graphs. Each run is an `agent_runs` row with a trace ID.
- **Tools:** each tool has a Pydantic input/output schema. Inputs from the model are
  validated before execution; invalid inputs go back to the model as a typed error.
- **Read tools** (search, read page, list tasks) run directly under the user's
  authorisation context. **Write tools** only add operations to the run's changeset.
- **Limits:** maximum steps, wall-clock timeout, token budget, and retry with backoff for
  transient provider errors. Cancellation propagates from the client (or voice
  interruption) to the running graph.
- **Evaluation:** 30–50 scripted tasks with expected changesets, scored in CI.

## LLM provider abstraction

`LLMProvider` (Protocol in `devasya_api.llm`) exposes chat completion, streaming and
structured output. Groq is the first implementation; OpenAI and others are added
behind the same interface. Provider choice, model name and keys come from settings.
Every call is traced to Langfuse with token counts and cost.

## Retrieval (M3)

Implements the `Retriever` protocol (`devasya_api.retrieval`):

1. **Lexical:** PostgreSQL full-text search on `document_chunks.tsv` (`websearch_to_tsquery`,
   `ts_rank_cd`), plus `pg_trgm` for fuzzy titles.
2. **Semantic:** bi-encoder embeddings (Sentence Transformers, `bge-small` family to
   start) in `pgvector` with an HNSW index, cosine distance.
3. **Fusion:** Reciprocal Rank Fusion, `score = Σ 1 / (k + rank)` with `k = 60`.
4. **Reranking:** a cross-encoder rescoring the top 50 fused candidates.
5. **Grounding:** answers cite chunk IDs with source offsets. When the top evidence is
   below a calibrated threshold, the answer is "I don't know" instead of a guess.

All queries run under the requesting user's RLS context, so retrieval cannot return
chunks from other workspaces. Embedding failures are errors, never zero vectors or
dummy embeddings.

Metrics: Recall@5, MRR and nDCG@10 on a frozen, versioned set of 150–300 labelled
questions (`ml/evaluation`).

## MCP (M4)

The official MCP Python SDK is used for both directions:

- **Server:** Devasya exposes search, read and changeset-proposing tools so Claude,
  ChatGPT or Cursor can work in a workspace. Write tools from external clients also
  produce changesets that need approval. Auth uses per-user OAuth/token scopes.
- **Client:** Devasya calls user-configured external MCP servers. Tools from external
  servers are untrusted: their outputs are treated as data, and their write actions go
  through the changeset flow.

M1 provides the interface boundary only (`devasya_api.mcp`). The legacy MCP tool
adapters in `legacy/backend/mcp/` are reference material, not ported code.

## ML/DL boundaries

Training and evaluation live in `ml/` (a separate uv project) and never run inside the
API process. The API only loads versioned artifacts described by
`devasya_ml.common.artifacts.ModelArtifact` (name, semantic version, task, base model,
dataset version, metrics, Git SHA, SHA-256 of weights). Weights and datasets are not in
Git.

| Component               | Directory              | Metric                                              |
| ----------------------- | ---------------------- | --------------------------------------------------- |
| Embedding fine-tune     | `ml/embeddings`        | Recall@k improvement over the stock model           |
| Auto-filing classifier  | `ml/auto_filing`       | Accuracy, latency and cost against direct LLM calls |
| Entity resolution       | `ml/entity_resolution` | Merge precision and recall                          |
| Cross-encoder reranking | `ml/reranking`         | nDCG@10, MRR                                        |
| Speech                  | `ml/speech`            | WER on Hinglish samples, time to first reply        |
| Shared training         | `ml/training`          | –                                                   |
| Offline evaluation      | `ml/evaluation`        | Harness and frozen eval sets                        |

If a model is unavailable, the feature reports an error or falls back to a documented
non-ML path (for example lexical-only search). It never substitutes zero vectors or a
dummy model.

## Implementation status (M3)

The retrieval section above was the M1 plan (`document_chunks`). M3 implemented it on the
projected `blocks` table instead: see [knowledge-engine.md](knowledge-engine.md),
[hybrid-retrieval.md](hybrid-retrieval.md), [reranking.md](reranking.md),
[grounded-answer-generation.md](grounded-answer-generation.md) and the measured results in
[ml-evaluation.md](ml-evaluation.md). The lexical stage ORs stemmed query terms (the AND form
measured far worse).
