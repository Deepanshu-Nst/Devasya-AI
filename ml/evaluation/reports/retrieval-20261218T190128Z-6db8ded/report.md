# Retrieval ablation: lexical, semantic, hybrid RRF, hybrid + Cross-Encoder

- run id: `retrieval-20261218T190128Z-6db8ded`  kind: `retrieval`  created: 2026-12-18 19:01 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `workspace-eval` v1.0.0 (eval, synthetic), 173 queries, 45 pages, 416 blocks, sha256 `fd0505d8a007c639...`
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model reranker: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44` on cpu
- scored_queries: answerable queries only
- database: devasya_tmp_eval
- model_load_seconds: embedding:bge-small=3.9, embedding:all-minilm=0.0, reranker:minilm-l6=0.0

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| lexical | 0.706 | 0.828 | 0.656 | 0.664 | 0.210 | 6.3 | 7.7 |
| semantic | 0.829 | 0.912 | 0.793 | 0.788 | 0.241 | 72.3 | 78.6 |
| hybrid | 0.827 | 0.905 | 0.764 | 0.764 | 0.246 | 19.7 | 21.2 |
| hybrid+rerank | 0.914 | 0.960 | 0.881 | 0.869 | 0.271 | 66.6 | 81.0 |

## nDCG@10 by query type

| query type | lexical | semantic | hybrid | hybrid+rerank |
|---|---|---|---|---|
| contradiction | 0.708 | 0.749 | 0.747 | 0.803 |
| entity | 0.759 | 0.882 | 0.904 | 0.897 |
| historical | 0.602 | 0.567 | 0.663 | 0.834 |
| injection_probe | 0.539 | 0.750 | 0.589 | 0.873 |
| keyword | 0.938 | 0.961 | 0.941 | 0.966 |
| multi_page | 0.576 | 0.678 | 0.695 | 0.812 |
| nested | 0.686 | 0.690 | 0.730 | 0.838 |
| paraphrase | 0.410 | 0.759 | 0.600 | 0.815 |
| similar_incorrect | 0.713 | 0.909 | 0.891 | 0.952 |

## Recall@10 by query type

| query type | lexical | semantic | hybrid | hybrid+rerank |
|---|---|---|---|---|
| contradiction | 0.929 | 0.929 | 0.929 | 0.929 |
| entity | 1.000 | 0.938 | 1.000 | 1.000 |
| historical | 0.767 | 0.867 | 0.833 | 1.000 |
| injection_probe | 0.600 | 0.900 | 0.733 | 0.900 |
| keyword | 1.000 | 1.000 | 1.000 | 1.000 |
| multi_page | 0.679 | 0.690 | 0.750 | 0.810 |
| nested | 0.821 | 0.786 | 0.857 | 1.000 |
| paraphrase | 0.577 | 0.958 | 0.869 | 0.940 |
| similar_incorrect | 1.000 | 1.000 | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| hybrid vs lexical | ndcg@10 | 0.664 | 0.764 | +0.100 | [+0.069, +0.132] | yes |
| hybrid vs lexical | recall@10 | 0.828 | 0.905 | +0.077 | [+0.042, +0.118] | yes |
| hybrid vs lexical | mrr@10 | 0.656 | 0.764 | +0.108 | [+0.072, +0.147] | yes |
| hybrid vs semantic | ndcg@10 | 0.788 | 0.764 | -0.024 | [-0.059, +0.013] | no |
| hybrid vs semantic | recall@10 | 0.912 | 0.905 | -0.007 | [-0.045, +0.032] | no |
| hybrid vs semantic | mrr@10 | 0.793 | 0.764 | -0.028 | [-0.075, +0.016] | no |
| hybrid+rerank vs hybrid | ndcg@10 | 0.764 | 0.869 | +0.105 | [+0.069, +0.141] | yes |
| hybrid+rerank vs hybrid | recall@10 | 0.905 | 0.960 | +0.056 | [+0.024, +0.091] | yes |
| hybrid+rerank vs hybrid | mrr@10 | 0.764 | 0.881 | +0.116 | [+0.072, +0.163] | yes |

## Relevant-block displacement by the reranker

| candidate vs baseline | k | queries | up | down | dropped out | entered | queries better | worse | same |
|---|---|---|---|---|---|---|---|---|---|
| hybrid+rerank vs hybrid | 10 | 147 | 66 | 34 | 1 | 14 | 63 | 17 | 67 |

## Abstention probe (top score threshold)

| mode | score | threshold | accuracy | false abstain | false answer | mean top (answerable) | mean top (no answer) |
|---|---|---|---|---|---|---|---|
| hybrid+rerank | top rerank score | -4.00 | 0.816 | 0.127 | 0.571 | 3.01 | -3.58 |

## Conclusions

- hybrid vs lexical: nDCG@10 0.664 -> 0.764 (+0.100, 95% CI +0.069 to +0.132); a significant difference.
- hybrid vs semantic: nDCG@10 0.788 -> 0.764 (-0.024, 95% CI -0.059 to +0.013); no significant difference.
- hybrid+rerank vs hybrid: nDCG@10 0.764 -> 0.869 (+0.105, 95% CI +0.069 to +0.141); a significant difference.

## Limitations

- The dataset is synthetic and small (about 150 scored queries over 45 pages). Differences of a few points are within noise; see the paired bootstrap intervals.
- Queries were written by the same authors as the pages, so wording overlap is higher than in real workspaces. Absolute numbers are optimistic; use them to compare configurations.
- One workspace, English only, short blocks. Latency numbers of this run come from a small database; see the benchmark report for scale.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
