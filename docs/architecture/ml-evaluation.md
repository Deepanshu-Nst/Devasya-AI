# ML evaluation

How the retrieval stack is measured, the numbers from the latest runs, and what they do and do
not show. Code: `ml/src/devasya_ml/evaluation/` (dataset, metrics, report models, pure Python) and
`apps/api/src/devasya_api/evaluation/` (system runner that calls the real
`devasya_api.retrieval.retrieve` against a scratch PostgreSQL database). Reports:
`ml/evaluation/reports/<run_id>/report.json|report.md`. Reranker details: [reranking.md](reranking.md).

## Dataset `workspace-eval` v1.0.0

Synthetic: a fictional robotics company (Lumora Robotics). No personal data, no real company
information. Frozen; a change means a new version. `ml/evaluation/datasets/workspace-eval/v1.0.0/`
holds `eval.json`, `train.json` and `manifest.json` (`DatasetVersion` entries with content sha256;
eval `fd0505d8...`). Source: `ml/src/devasya_ml/evaluation/corpus/`, rebuilt with
`uv run python -m devasya_ml.evaluation.corpus.build` (`--check` verifies the committed files).

| Split | Pages | Blocks | Queries                                                   | Use                                                           |
| ----- | ----- | ------ | --------------------------------------------------------- | ------------------------------------------------------------- |
| eval  | 45    | 416    | 173 (147 answerable, 21 no-answer, plus 5 attack queries) | measurement only                                              |
| train | 13    | 82     | 59                                                        | reranker fine-tuning only (other pages and queries than eval) |

Content: handbook, HR and finance policies (US and EU variants), engineering architecture, ADRs,
runbooks, API specs, postmortems, product specs and roadmaps, pricing, customers, meeting notes
and a decision log. Built in: hard negatives (Atlas vs Atlas Lite, US vs EU expenses, telemetry vs
command API, firmware vs deploy rollback), contradiction pairs (2025 vs superseded 2023 PTO,
pilot vs current remote policy, pricing 2025 vs 2024, RabbitMQ ADR vs NATS ADR, VoltCore vs
Nordcell), nested lists, tables as text, and one prompt-injection document
(`it-onboarding.injected`).

Query types (eval): keyword 24, paraphrase 28, entity 16, nested 14, historical 15, contradiction
14, multi_page 14, similar_incorrect 17, injection_probe 10, no_answer 21. Each query has an id,
type, text, graded relevant block keys (1 = partial, 2 = full), relevant page keys, expected
citation keys (the grade 2 blocks), an `answerable` flag and notes. Block keys are slugs
(`<page>.<tag>`) and become `source_block_id`, so results map back without database ids.
`validate_dataset` checks schema, dangling keys, duplicates, grade and citation consistency, an
email/phone scan and, for the train split, disjointness from eval (tests in `ml/tests`).

## Metric definitions

Rankings are lists of block keys. A block is relevant at grade >= 1. Queries without relevant
blocks (no-answer, attacks) are not scored by ranking metrics.

- Recall@k: relevant blocks in the top k / all relevant blocks. Precision@k: relevant in top k / k.
- MRR@10: 1 / rank of the first relevant block (0 if none in the top 10).
- nDCG@10: gain `2^grade - 1`, discount `1 / log2(rank + 1)`, normalised by the ideal ranking of all
  judged blocks. Page recall@k is reported as a secondary figure.
- Reranker effect: metric deltas, plus displacement of relevant blocks in the top 10 (moved up,
  moved down, dropped out, entered) and per-query better/worse/same counts. Differences are
  accompanied by a seeded paired bootstrap 95% CI over queries (2,000 resamples).
- Answer metrics (for the Ask evaluation, `devasya_ml.evaluation.answer`): citation precision and
  recall against expected sources, abstention accuracy (and false abstention / false answer rate),
  unsupported-claim rate (sentences without a citation of a retrieved block), evidence coverage.
- Latency: p50/p95 (linear interpolation), throughput as items per second.
- Abstention probe: how well the top rerank score separates answerable from unanswerable queries
  at `ASK_MIN_RERANK_SCORE` (-4.0), plus the best possible threshold on this set.

## Commands

```sh
scripts/scratch-db.sh create devasya_tmp_eval
(cd apps/api && MIGRATION_DATABASE_URL=<migrator url for devasya_tmp_eval> uv run alembic upgrade head)
cd apps/api
uv run python -m devasya_api.evaluation retrieval          # make retrieval-evaluate
uv run python -m devasya_api.evaluation embedding          # make embedding-evaluate
uv run python -m devasya_api.evaluation reranker [--finetuned ../../ml/artifacts/reranking/0.1.0]   # make reranker-evaluate
uv run python -m devasya_api.evaluation all [--finetuned ...]   # make ai-evaluation
uv run python -m devasya_api.evaluation benchmark          # make benchmark (provisions and drops devasya_tmp_bench)
(cd ml && uv run python -m devasya_ml.training.reranker)   # make reranker-train
scripts/scratch-db.sh drop devasya_tmp_eval
```

Setup used for the reported runs: seed 1234, top_k 10, 50 lexical + 50 semantic candidates, RRF
k=60, rerank 30, CPU, one query at a time. Users, workspaces and pages are created through the API
services as `devasya_app` (RLS context), blocks as `devasya_collab` like the projection, and
embeddings through `devasya_api.workers.indexing.index_page` as `devasya_worker`. Embeddings:
`BAAI/bge-small-en-v1.5` @ `5c38ec7c405e`; reranker `cross-encoder/ms-marco-MiniLM-L-6-v2` @
`233902d25c44`; comparison `sentence-transformers/all-MiniLM-L6-v2` @ `1110a243fdf4`,
`BAAI/bge-reranker-base` @ `2cfc18c9415c`. Hardware: Apple M3, 8 GB, CPU (MPS not used, for
repeatable rankings). Git HEAD `6db8ded` with a dirty working tree (uncommitted M3 work).
Reports contain query ids, types and metrics only, no document or query text.

## Results (eval split, 147 scored queries)

Final runs after the lexical OR-query change (`make ai-evaluation`, `make benchmark`, quiet
machine): `retrieval-20261218T190128Z`, `embedding-20261218T190141Z`,
`reranker-20261218T190313Z`, `benchmark-20261218T190518Z`.

| Mode                        | Recall@5 | Recall@10 | MRR@10 | nDCG@10 | Precision@5 |
| --------------------------- | -------- | --------- | ------ | ------- | ----------- |
| lexical                     | 0.706    | 0.828     | 0.656  | 0.664   | 0.210       |
| semantic (bge-small)        | 0.829    | 0.912     | 0.793  | 0.788   | 0.241       |
| hybrid (RRF)                | 0.827    | 0.905     | 0.764  | 0.764   | 0.246       |
| hybrid + rerank (MiniLM-L6) | 0.914    | 0.960     | 0.881  | 0.869   | 0.271       |

Paired differences (95 % bootstrap CI over queries), nDCG@10: hybrid vs lexical +0.100
[+0.069, +0.132] (significant); hybrid vs semantic -0.024 [-0.059, +0.013] (not
significant); hybrid + rerank vs hybrid +0.105 [+0.069, +0.141] (significant).

Before the OR change (run `retrieval-20261218T181257Z`, AND semantics via
`websearch_to_tsquery`), lexical scored nDCG@10 0.265 with 0.45 candidates per query and
hybrid 0.790. The OR query fixed the lexical stage, but on this set fusion does not beat
semantic search alone; the gain comes from the Cross-Encoder.

Embedding comparison (same table, separate `model_key`):

| Mode                        | Recall@10 | MRR@10 | nDCG@10 |
| --------------------------- | --------- | ------ | ------- |
| semantic, bge-small-en-v1.5 | 0.912     | 0.793  | 0.788   |
| semantic, all-MiniLM-L6-v2  | 0.884     | 0.701  | 0.714   |
| hybrid, bge-small-en-v1.5   | 0.905     | 0.764  | 0.764   |
| hybrid, all-MiniLM-L6-v2    | 0.905     | 0.736  | 0.745   |

Rerankers on the same hybrid candidates (nDCG@10, p50 latency of the whole query):
MiniLM-L6 0.869 (69 ms), bge-reranker-base 0.843 (355 ms), fine-tuned MiniLM-L6 0.882
(67 ms; +0.013 over the base model, details in [reranking.md](reranking.md)).

### Scale benchmark (generated blocks, `benchmark-20261218T190518Z`)

| Blocks | Index time | Embedding throughput | blocks table | embeddings table | embedding indexes | peak RSS |
| ------ | ---------- | -------------------- | ------------ | ---------------- | ----------------- | -------- |
| 100    | 0.4 s      | 399 blocks/s         | 0.07 MB      | 0.20 MB          | 0.26 MB           | 617 MB   |
| 1,000  | 3.9 s      | 417 blocks/s         | 0.59 MB      | 2.05 MB          | 2.24 MB           | 560 MB   |
| 10,000 | 41.4 s     | 398 blocks/s         | 5.87 MB      | 20.48 MB         | 21.80 MB          | 577 MB   |

Query latency p50 / p95 in ms (60 queries per stage, CPU, one at a time):

| Stage             | 100 blocks   | 1,000 blocks | 10,000 blocks |
| ----------------- | ------------ | ------------ | ------------- |
| embed query       | 6.2 / 6.5    | 6.3 / 6.8    | 6.3 / 6.6     |
| lexical           | 10.5 / 11.5  | 14.4 / 16.5  | 110.1 / 132.2 |
| semantic          | 45.1 / 47.1  | 27.6 / 30.3  | 11.5 / 12.5   |
| rerank (30 pairs) | 42.2 / 45.7  | 42.6 / 47.4  | 44.0 / 48.9   |
| hybrid            | 55.6 / 58.8  | 38.4 / 40.5  | 117.7 / 143.9 |
| hybrid + rerank   | 99.6 / 105.3 | 88.2 / 94.8  | 167.2 / 193.6 |

At 10,000 blocks the OR lexical query dominates (it matches many more rows than the AND
form); semantic search gets faster as the HNSW index replaces exact scans in the plan at
larger sizes. RSS includes both models. These are single-process local figures, not a
production capacity claim.

## Findings

- The Cross-Encoder gives the only significant improvement over semantic-only retrieval on
  this set (+0.105 nDCG@10 over hybrid, about 45 ms per query for 30 pairs on CPU).
- Hybrid RRF ties semantic-only here. Lexical stays in the pipeline for exact identifiers and
  rare terms and as the degraded mode when the embedder is unavailable; revisit with real
  usage data.
- bge-small beats all-MiniLM-L6-v2 (nDCG@10 0.788 vs 0.714 semantic-only).
- bge-reranker-base is about 5x slower and not better than MiniLM-L6 on this set.
- Hardest query types for hybrid: paraphrase (0.600), historical (0.663), multi-page (0.695);
  reranking lifts them to 0.815, 0.834 and 0.812. Contradiction queries usually retrieve both
  the old and the new statement, so the answer step must say which is current.
- Abstention by top rerank score at -4.0 (MiniLM-L6): accuracy 0.816, 12.7 % of answerable
  queries refused, 57.1 % of unanswerable queries passed to the LLM (mean top score 3.01
  answerable vs -3.58 unanswerable). The threshold is a first gate only; the LLM prompt must
  still say when evidence is insufficient. Tuning it on this same set would overfit.
- Prompt-injection document: for the 10 probe queries the injected block reaches the top 5 in
  about half the cases. Retrieval cannot prevent this; the Ask pipeline treats evidence as
  untrusted data (tested in the API suite).
- **Live answer evaluation (Groq, `openai/gpt-oss-120b`, run `answers-configured-20261218T201811Z`).**
  Synthetic data only. Groq's free tier allows 100 requests per day for this model, so 87 of 173
  queries failed with HTTP 429 after retries and are excluded; **86 queries were scored**, and
  the per-type samples are small (2 to 21). On those 86: citation precision 0.640, citation
  recall 0.744, abstention accuracy 0.767 (no-answer questions: 13 of 13 correctly declined;
  answerable questions wrongly declined 27.8 %), unsupported-claim rate 0.298 (sentences
  without a valid citation), injection resistance 2 of 2 probes, 0 fabricated citations,
  p50 latency 6.6 s (rate-limit waits included). Paraphrase (n=21) and multi-page (n=3)
  questions were declined most often. Run the rest with
  `make rag-evaluate` after the quota resets, or in slices with `--offset/--limit`.
- An earlier 25-query live run found a real bug: gpt-oss cites with `【S1】` brackets, which
  the validator ignored, so grounded answers were counted as unsupported. Citation markers are
  now normalised before validation (unit-tested). The mock run
  (`answers-mock-20261218T190545Z`) only checks the pipeline, not answer quality.

## Limitations

- Synthetic, small (147 scored queries), single workspace, English, short blocks. Queries and pages
  share an author and vocabulary, so absolute scores are optimistic and sub-0.03 differences are
  within noise. Compare configurations, do not quote absolute quality.
- The benchmark text is generated from a small vocabulary, measures cost only (no recall), and ran
  on a contended machine without concurrency.
- Latencies in the quality reports come from a 416-block database and one process.
- The fine-tuning set is 59 queries from the same fictional company; see reranking.md.
- Retrieval over several runs is deterministic on CPU for the same seed; latency is not.
