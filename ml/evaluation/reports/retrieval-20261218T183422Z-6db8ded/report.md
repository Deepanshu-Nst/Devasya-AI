# Retrieval ablation: lexical, semantic, hybrid RRF, hybrid + Cross-Encoder

- run id: `retrieval-20261218T183422Z-6db8ded`  kind: `retrieval`  created: 2026-12-18 18:34 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `workspace-eval` v1.0.0 (eval, synthetic), 173 queries, 45 pages, 416 blocks, sha256 `fd0505d8a007c639...`
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model reranker: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44` on cpu
- scored_queries: answerable queries only
- database: devasya_tmp_eval
- model_load_seconds: embedding:bge-small=7.4, reranker:minilm-l6=0.3

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| lexical | 0.711 | 0.831 | 0.643 | 0.657 | 0.210 | 11.2 | 34.6 |
| semantic | 0.829 | 0.912 | 0.793 | 0.788 | 0.241 | 26.7 | 36.0 |
| hybrid | 0.815 | 0.912 | 0.760 | 0.762 | 0.241 | 53.0 | 101.5 |
| hybrid+rerank | 0.910 | 0.954 | 0.874 | 0.862 | 0.271 | 203.8 | 493.0 |

## nDCG@10 by query type

| query type | lexical | semantic | hybrid | hybrid+rerank |
|---|---|---|---|---|
| contradiction | 0.702 | 0.749 | 0.738 | 0.803 |
| entity | 0.787 | 0.882 | 0.880 | 0.897 |
| historical | 0.567 | 0.567 | 0.650 | 0.834 |
| injection_probe | 0.539 | 0.750 | 0.632 | 0.873 |
| keyword | 0.946 | 0.961 | 0.959 | 0.966 |
| multi_page | 0.589 | 0.678 | 0.698 | 0.812 |
| nested | 0.717 | 0.690 | 0.783 | 0.839 |
| paraphrase | 0.351 | 0.759 | 0.583 | 0.779 |
| similar_incorrect | 0.717 | 0.909 | 0.856 | 0.952 |

## Recall@10 by query type

| query type | lexical | semantic | hybrid | hybrid+rerank |
|---|---|---|---|---|
| contradiction | 0.929 | 0.929 | 0.929 | 0.929 |
| entity | 1.000 | 0.938 | 1.000 | 1.000 |
| historical | 0.767 | 0.867 | 0.867 | 1.000 |
| injection_probe | 0.600 | 0.900 | 0.733 | 0.900 |
| keyword | 1.000 | 1.000 | 1.000 | 1.000 |
| multi_page | 0.714 | 0.690 | 0.750 | 0.810 |
| nested | 0.821 | 0.786 | 0.929 | 1.000 |
| paraphrase | 0.577 | 0.958 | 0.851 | 0.905 |
| similar_incorrect | 1.000 | 1.000 | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| hybrid vs lexical | ndcg@10 | 0.657 | 0.762 | +0.104 | [+0.071, +0.140] | yes |
| hybrid vs lexical | recall@10 | 0.831 | 0.912 | +0.080 | [+0.042, +0.124] | yes |
| hybrid vs lexical | mrr@10 | 0.643 | 0.760 | +0.117 | [+0.077, +0.162] | yes |
| hybrid vs semantic | ndcg@10 | 0.788 | 0.762 | -0.026 | [-0.063, +0.012] | no |
| hybrid vs semantic | recall@10 | 0.912 | 0.912 | +0.000 | [-0.041, +0.043] | no |
| hybrid vs semantic | mrr@10 | 0.793 | 0.760 | -0.032 | [-0.078, +0.014] | no |
| hybrid+rerank vs hybrid | ndcg@10 | 0.762 | 0.862 | +0.101 | [+0.066, +0.136] | yes |
| hybrid+rerank vs hybrid | recall@10 | 0.912 | 0.954 | +0.042 | [+0.017, +0.073] | yes |
| hybrid+rerank vs hybrid | mrr@10 | 0.760 | 0.874 | +0.114 | [+0.069, +0.160] | yes |

## Relevant-block displacement by the reranker

| candidate vs baseline | k | queries | up | down | dropped out | entered | queries better | worse | same |
|---|---|---|---|---|---|---|---|---|---|
| hybrid+rerank vs hybrid | 10 | 147 | 62 | 32 | 2 | 12 | 57 | 14 | 76 |

## Abstention probe (top score threshold)

| mode | score | threshold | accuracy | false abstain | false answer | mean top (answerable) | mean top (no answer) |
|---|---|---|---|---|---|---|---|
| hybrid+rerank | top rerank score | -4.00 | 0.810 | 0.134 | 0.571 | 2.96 | -3.58 |

## Conclusions

- hybrid vs lexical: nDCG@10 0.657 -> 0.762 (+0.104, 95% CI +0.071 to +0.140); a significant difference.
- hybrid vs semantic: nDCG@10 0.788 -> 0.762 (-0.026, 95% CI -0.063 to +0.012); no significant difference.
- hybrid+rerank vs hybrid: nDCG@10 0.762 -> 0.862 (+0.101, 95% CI +0.066 to +0.136); a significant difference.

## Limitations

- The dataset is synthetic and small (about 150 scored queries over 45 pages). Differences of a few points are within noise; see the paired bootstrap intervals.
- Queries were written by the same authors as the pages, so wording overlap is higher than in real workspaces. Absolute numbers are optimistic; use them to compare configurations.
- One workspace, English only, short blocks. Latency numbers of this run come from a small database; see the benchmark report for scale.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
