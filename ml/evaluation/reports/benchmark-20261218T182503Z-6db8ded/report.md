# Retrieval benchmark: 100 / 1,000 / 10,000 generated blocks

- run id: `benchmark-20261218T182503Z-6db8ded`  kind: `benchmark`  created: 2026-12-18 18:25 UTC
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
| 100 | 10 | 0.9 | 151.5 | 0.07 | 0.20 | 0.26 | 551 |
| 1000 | 100 | 7.5 | 211.6 | 0.59 | 2.05 | 2.22 | 566 |
| 10000 | 1000 | 129.9 | 121.8 | 5.87 | 20.48 | 21.82 | 407 |

Latency p50 / p95 in ms per query:

| stage | 100 blocks | 1000 blocks | 10000 blocks |
|---|---|---|---|
| embed_query (stage) | 10.5 / 12.1 | 12.5 / 19.3 | 19.1 / 34.1 |
| hybrid | 94.8 / 100.8 | 57.9 / 90.5 | 273.5 / 843.3 |
| hybrid+rerank | 104.8 / 170.5 | 124.5 / 137.1 | 474.7 / 2070.3 |
| lexical | 15.9 / 18.7 | 15.1 / 17.4 | 132.8 / 246.7 |
| rerank (stage) | 78.0 / 115.0 | 68.4 / 78.8 | 159.6 / 671.7 |
| semantic | 81.0 / 87.6 | 47.1 / 64.1 | 38.3 / 65.4 |

## Limitations

- Generated text is repetitive and unlike real documents; vector search recall is not measured here, only cost.
- Single process, one query at a time, local Postgres in Docker; no concurrency.
- Measured on a shared development laptop while other processes were running (load average 6 to 9, memory pressure on an 8 GB machine). Latencies are noisy (small sizes were not faster than larger ones in places) and RSS is distorted by macOS memory compression: peak RSS is below the 100-block value at 10,000 blocks, so treat RSS as indicative only.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
