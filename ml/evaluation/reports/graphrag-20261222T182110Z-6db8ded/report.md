# GraphRAG retrieval: hybrid vs hybrid + knowledge graph (retrieval level, no LLM)

- run id: `graphrag-20261222T182110Z-6db8ded`  kind: `graphrag`  created: 2026-12-22 18:21 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `graphrag-questions` v1.0.0 (eval, synthetic), 34 queries, 45 pages, 416 blocks, sha256 `e419745b52813358...`
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model reranker: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44` on cpu
- scored_queries: answerable questions only
- database: devasya_tmp_graph_eval
- extractor: heuristic-v1
- graph_max_depth: 2
- graph_max_nodes: 60
- graph_auto_merge_threshold: 0.92
- graph_candidate_threshold: 0.75
- graph_build: {"pages": 45, "merged": 0, "archived_pages": 0, "failed_page_updates": 0, "nodes": 141, "edges": 197, "seconds": 1.53}
- model_load_seconds: embedding:bge-small=3.9, reranker:minilm-l6=0.0

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | precision@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| hybrid | 0.817 | 0.897 | 0.738 | 0.678 | 0.379 | 0.221 | 79.1 | 86.7 |
| hybrid+graph | 0.834 | 0.914 | 0.702 | 0.676 | 0.393 | 0.229 | 98.3 | 127.9 |
| hybrid+rerank | 0.762 | 0.891 | 0.934 | 0.774 | 0.357 | 0.218 | 95.8 | 191.7 |
| hybrid+rerank+graph | 0.762 | 0.891 | 0.934 | 0.774 | 0.357 | 0.218 | 94.3 | 121.1 |
| hybrid+rerank+graph[rrf-final] | 0.806 | 0.938 | 0.790 | 0.734 | 0.386 | 0.232 | 91.8 | 110.3 |

## nDCG@10 by query type

| query type | hybrid | hybrid+graph | hybrid+rerank | hybrid+rerank+graph | hybrid+rerank+graph[rrf-final] |
|---|---|---|---|---|---|
| entity_centric | 0.890 | 0.914 | 0.903 | 0.903 | 0.886 |
| multi_hop | 0.549 | 0.562 | 0.599 | 0.599 | 0.601 |
| relation_lookup | 0.703 | 0.653 | 0.946 | 0.946 | 0.818 |

## Recall@10 by query type

| query type | hybrid | hybrid+graph | hybrid+rerank | hybrid+rerank+graph | hybrid+rerank+graph[rrf-final] |
|---|---|---|---|---|---|
| entity_centric | 0.980 | 0.980 | 0.932 | 0.932 | 0.980 |
| multi_hop | 0.827 | 0.865 | 0.801 | 0.801 | 0.878 |
| relation_lookup | 0.938 | 0.938 | 1.000 | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| hybrid+graph vs hybrid | recall@5 | 0.817 | 0.834 | +0.017 | [+0.000, +0.046] | no |
| hybrid+graph vs hybrid | recall@10 | 0.897 | 0.914 | +0.018 | [-0.042, +0.083] | no |
| hybrid+graph vs hybrid | ndcg@10 | 0.678 | 0.676 | -0.003 | [-0.072, +0.054] | no |
| hybrid+graph vs hybrid | mrr@10 | 0.738 | 0.702 | -0.036 | [-0.143, +0.062] | no |
| hybrid+rerank+graph vs hybrid+rerank | recall@5 | 0.762 | 0.762 | +0.000 | [+0.000, +0.000] | no |
| hybrid+rerank+graph vs hybrid+rerank | recall@10 | 0.891 | 0.891 | +0.000 | [+0.000, +0.000] | no |
| hybrid+rerank+graph vs hybrid+rerank | ndcg@10 | 0.774 | 0.774 | +0.000 | [+0.000, +0.000] | no |
| hybrid+rerank+graph vs hybrid+rerank | mrr@10 | 0.934 | 0.934 | +0.000 | [+0.000, +0.000] | no |
| hybrid+rerank+graph[rrf-final] vs hybrid+rerank | recall@5 | 0.762 | 0.806 | +0.044 | [-0.006, +0.110] | no |
| hybrid+rerank+graph[rrf-final] vs hybrid+rerank | recall@10 | 0.891 | 0.938 | +0.048 | [+0.000, +0.107] | no |
| hybrid+rerank+graph[rrf-final] vs hybrid+rerank | ndcg@10 | 0.774 | 0.734 | -0.040 | [-0.102, +0.023] | no |
| hybrid+rerank+graph[rrf-final] vs hybrid+rerank | mrr@10 | 0.934 | 0.790 | -0.144 | [-0.251, -0.038] | yes |

## Summary

| metric | value |
|---|---|
| hybrid+rerank_recall@10 | 0.891 |
| hybrid+rerank+graph_recall@10 | 0.891 |
| hybrid+rerank_ndcg@10 | 0.774 |
| hybrid+rerank+graph_ndcg@10 | 0.774 |
| hybrid+rerank_mrr@10 | 0.934 |
| hybrid+rerank+graph_mrr@10 | 0.934 |
| hybrid+rerank+graph[rrf-final]_recall@10 | 0.938 |
| hybrid+rerank+graph[rrf-final]_ndcg@10 | 0.734 |
| hybrid+rerank+graph[rrf-final]_mrr@10 | 0.790 |
| graph_p95_ms | 12.760 |
| modes | hybrid, hybrid+graph, hybrid+rerank, hybrid+rerank+graph, hybrid+rerank+graph[rrf-final] |

## Details

### unanswerable

|  | would_answer_rate | answerable_kept_rate |
|---|---|---|
| hybrid+rerank | 1.000 | 1.000 |
| hybrid+rerank+graph | 1.000 | 1.000 |
| hybrid+rerank+graph[rrf-final] | 1.000 | 1.000 |

### abstention_threshold

```json
-4.0
```

### question_types

| key | value |
|---|---|
| multi_hop | 13 |
| relation_lookup | 8 |
| entity_centric | 7 |
| unanswerable | 6 |

### graph_build

| key | value |
|---|---|
| pages | 45 |
| merged | 0 |
| archived_pages | 0 |
| failed_page_updates | 0 |
| nodes | 141 |
| edges | 197 |
| seconds | 1.530 |

## Conclusions

- hybrid+graph vs hybrid: recall@10 0.897 -> 0.914 (+0.018, 95% CI -0.042 to +0.083); no significant difference.
- hybrid+graph vs hybrid: ndcg@10 0.678 -> 0.676 (-0.003, 95% CI -0.072 to +0.054); no significant difference.
- hybrid+rerank+graph vs hybrid+rerank: recall@10 0.891 -> 0.891 (+0.000, 95% CI +0.000 to +0.000); no significant difference.
- hybrid+rerank+graph vs hybrid+rerank: ndcg@10 0.774 -> 0.774 (+0.000, 95% CI +0.000 to +0.000); no significant difference.
- hybrid+rerank+graph[rrf-final] vs hybrid+rerank: recall@10 0.891 -> 0.938 (+0.048, 95% CI +0.000 to +0.107); no significant difference.
- hybrid+rerank+graph[rrf-final] vs hybrid+rerank: ndcg@10 0.774 -> 0.734 (-0.040, 95% CI -0.102 to +0.023); no significant difference.

## Limitations

- In-sample: the heuristic-v1 patterns were written while reading these eval pages, so the extraction scores are not a held-out estimate. A held-out sanity check on the 13 train-split pages (no gold) is in details.heldout_train_split.
- Synthetic, small data: 16 annotated pages and 34 questions over one fictional company. Differences of a few points are within noise (see the bootstrap intervals).
- The gold annotations and questions were written by the same team that wrote the extractor, from the pages; absolute numbers are optimistic for real workspaces.
- The extractor is a deterministic pattern extractor (heuristic-v1); the optional LLM relation extraction was not evaluated (no external LLM calls in this run).
- Retrieval level only: whether an answer generated from the fused evidence is better was not measured here.
- The worker role cannot read pages.parent_page_id or blocks.properties on this schema, so structural parent/link edges were not exercised (the eval corpus is flat anyway).

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
