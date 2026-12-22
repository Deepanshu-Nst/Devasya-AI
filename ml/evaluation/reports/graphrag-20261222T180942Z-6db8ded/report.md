# GraphRAG retrieval: hybrid vs hybrid + knowledge graph (retrieval level, no LLM)

- run id: `graphrag-20261222T180942Z-6db8ded`  kind: `graphrag`  created: 2026-12-22 18:09 UTC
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
- graph_build: {"pages": 45, "merged": 0, "archived_pages": 0, "failed_page_updates": 0, "nodes": 142, "edges": 199, "seconds": 1.57}
- model_load_seconds: embedding:bge-small=4.3, reranker:minilm-l6=0.0

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | precision@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| hybrid | 0.781 | 0.867 | 0.714 | 0.661 | 0.371 | 0.214 | 78.7 | 83.1 |
| hybrid+graph | 0.834 | 0.903 | 0.668 | 0.655 | 0.393 | 0.225 | 91.8 | 103.1 |
| hybrid+rerank | 0.762 | 0.891 | 0.934 | 0.774 | 0.357 | 0.218 | 142.1 | 167.6 |
| hybrid+rerank+graph | 0.762 | 0.891 | 0.934 | 0.774 | 0.357 | 0.218 | 95.8 | 174.3 |

## nDCG@10 by query type

| query type | hybrid | hybrid+graph | hybrid+rerank | hybrid+rerank+graph |
|---|---|---|---|---|
| entity_centric | 0.896 | 0.855 | 0.903 | 0.903 |
| multi_hop | 0.518 | 0.546 | 0.599 | 0.599 |
| relation_lookup | 0.689 | 0.657 | 0.946 | 0.946 |

## Recall@10 by query type

| query type | hybrid | hybrid+graph | hybrid+rerank | hybrid+rerank+graph |
|---|---|---|---|---|
| entity_centric | 0.980 | 0.980 | 0.932 | 0.932 |
| multi_hop | 0.763 | 0.840 | 0.801 | 0.801 |
| relation_lookup | 0.938 | 0.938 | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| hybrid+graph vs hybrid | recall@5 | 0.781 | 0.834 | +0.053 | [+0.000, +0.141] | no |
| hybrid+graph vs hybrid | recall@10 | 0.867 | 0.903 | +0.036 | [+0.000, +0.095] | no |
| hybrid+graph vs hybrid | ndcg@10 | 0.661 | 0.655 | -0.006 | [-0.069, +0.047] | no |
| hybrid+graph vs hybrid | mrr@10 | 0.714 | 0.668 | -0.046 | [-0.148, +0.045] | no |
| hybrid+rerank+graph vs hybrid+rerank | recall@5 | 0.762 | 0.762 | +0.000 | [+0.000, +0.000] | no |
| hybrid+rerank+graph vs hybrid+rerank | recall@10 | 0.891 | 0.891 | +0.000 | [+0.000, +0.000] | no |
| hybrid+rerank+graph vs hybrid+rerank | ndcg@10 | 0.774 | 0.774 | +0.000 | [+0.000, +0.000] | no |
| hybrid+rerank+graph vs hybrid+rerank | mrr@10 | 0.934 | 0.934 | +0.000 | [+0.000, +0.000] | no |

## Summary

| metric | value |
|---|---|
| hybrid+rerank_recall@10 | 0.891 |
| hybrid+rerank+graph_recall@10 | 0.891 |
| hybrid+rerank_ndcg@10 | 0.774 |
| hybrid+rerank+graph_ndcg@10 | 0.774 |
| hybrid+rerank_mrr@10 | 0.934 |
| hybrid+rerank+graph_mrr@10 | 0.934 |
| graph_p95_ms | 17.700 |
| modes | hybrid, hybrid+graph, hybrid+rerank, hybrid+rerank+graph |

## Details

### unanswerable

|  | would_answer_rate | answerable_kept_rate |
|---|---|---|
| hybrid+rerank | 1.000 | 1.000 |
| hybrid+rerank+graph | 1.000 | 1.000 |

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
| nodes | 142 |
| edges | 199 |
| seconds | 1.570 |

## Conclusions

- hybrid+graph vs hybrid: recall@10 0.867 -> 0.903 (+0.036, 95% CI +0.000 to +0.095); no significant difference.
- hybrid+graph vs hybrid: ndcg@10 0.661 -> 0.655 (-0.006, 95% CI -0.069 to +0.047); no significant difference.
- hybrid+rerank+graph vs hybrid+rerank: recall@10 0.891 -> 0.891 (+0.000, 95% CI +0.000 to +0.000); no significant difference.
- hybrid+rerank+graph vs hybrid+rerank: ndcg@10 0.774 -> 0.774 (+0.000, 95% CI +0.000 to +0.000); no significant difference.

## Limitations

- In-sample: the heuristic-v1 patterns were written while reading these eval pages, so the extraction scores are not a held-out estimate. A held-out sanity check on the 13 train-split pages (no gold) is in details.heldout_train_split.
- Synthetic, small data: 16 annotated pages and 34 questions over one fictional company. Differences of a few points are within noise (see the bootstrap intervals).
- The gold annotations and questions were written by the same team that wrote the extractor, from the pages; absolute numbers are optimistic for real workspaces.
- The extractor is a deterministic pattern extractor (heuristic-v1); the optional LLM relation extraction was not evaluated (no external LLM calls in this run).
- Retrieval level only: whether an answer generated from the fused evidence is better was not measured here.
- The worker role cannot read pages.parent_page_id or blocks.properties on this schema, so structural parent/link edges were not exercised (the eval corpus is flat anyway).

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
