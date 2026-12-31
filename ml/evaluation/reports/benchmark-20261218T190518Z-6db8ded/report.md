# Retrieval benchmark: 100 / 1,000 / 10,000 generated blocks

- run id: `benchmark-20261218T190518Z-6db8ded`  kind: `benchmark`  created: 2026-12-18 19:05 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- device: cpu
- queries_per_stage: 60
- embedding_model: BAAI/bge-small-en-v1.5@5c38ec7c405e
- reranker_model: cross-encoder/ms-marco-MiniLM-L-6-v2@233902d25c44
- data: generated text from a fixed vocabulary, 10 blocks per page

## Benchmarks

| blocks | pages | index s | embed blocks/s | blocks MB | embeddings MB | embedding idx MB | peak RSS MB |
|---|---|---|---|---|---|---|---|
| 100 | 10 | 0.4 | 399.0 | 0.07 | 0.20 | 0.26 | 617 |
| 1000 | 100 | 3.9 | 417.2 | 0.59 | 2.05 | 2.24 | 560 |
| 10000 | 1000 | 41.4 | 398.4 | 5.87 | 20.48 | 21.80 | 577 |

Latency p50 / p95 in ms per query:

| stage | 100 blocks | 1000 blocks | 10000 blocks |
|---|---|---|---|
| embed_query (stage) | 6.2 / 6.5 | 6.3 / 6.8 | 6.3 / 6.6 |
| hybrid | 55.6 / 58.8 | 38.4 / 40.5 | 117.7 / 143.9 |
| hybrid+rerank | 99.6 / 105.3 | 88.2 / 94.8 | 167.2 / 193.6 |
| lexical | 10.5 / 11.5 | 14.4 / 16.5 | 110.1 / 132.2 |
| rerank (stage) | 42.2 / 45.7 | 42.6 / 47.4 | 44.0 / 48.9 |
| semantic | 45.1 / 47.1 | 27.6 / 30.3 | 11.5 / 12.5 |

## Limitations

- Generated text is repetitive and unlike real documents; vector search recall is not measured here, only cost.
- Single process, one query at a time, local Postgres in Docker; no concurrency.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
