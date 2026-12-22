# Reranker comparison on hybrid candidates

- run id: `reranker-20261218T181723Z-6db8ded`  kind: `reranker`  created: 2026-12-18 18:17 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `workspace-eval` v1.0.0 (eval, synthetic), 173 queries, 45 pages, 416 blocks, sha256 `fd0505d8a007c639...`
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model reranker:minilm-l6: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44` on cpu
- model reranker:bge-reranker-base: `BAAI/bge-reranker-base` @ `2cfc18c9415c` on cpu
- model reranker:finetuned: `artifact:reranking/0.1.0` @ `000000000000` on cpu
- database: devasya_tmp_eval
- model_load_seconds: embedding:bge-small=3.8, embedding:all-minilm=0.0, reranker:minilm-l6=0.1, reranker:bge-reranker-base=3.7, reranker:finetuned=0.1

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| hybrid | 0.836 | 0.918 | 0.796 | 0.790 | 0.242 | 22.6 | 33.0 |
| hybrid+rerank[minilm-l6] | 0.908 | 0.951 | 0.876 | 0.862 | 0.269 | 134.5 | 501.5 |
| hybrid+rerank[bge-reranker-base] | 0.895 | 0.933 | 0.845 | 0.827 | 0.264 | 735.3 | 1464.2 |
| hybrid+rerank[finetuned] | 0.914 | 0.954 | 0.892 | 0.873 | 0.272 | 199.8 | 831.2 |

## nDCG@10 by query type

| query type | hybrid | hybrid+rerank[minilm-l6] | hybrid+rerank[bge-reranker-base] | hybrid+rerank[finetuned] |
|---|---|---|---|---|
| contradiction | 0.730 | 0.803 | 0.811 | 0.817 |
| entity | 0.912 | 0.897 | 0.858 | 0.884 |
| historical | 0.567 | 0.792 | 0.818 | 0.823 |
| injection_probe | 0.750 | 0.934 | 0.918 | 0.934 |
| keyword | 0.966 | 0.966 | 0.947 | 0.966 |
| multi_page | 0.678 | 0.791 | 0.726 | 0.817 |
| nested | 0.690 | 0.781 | 0.795 | 0.778 |
| paraphrase | 0.759 | 0.828 | 0.726 | 0.856 |
| similar_incorrect | 0.909 | 0.952 | 0.894 | 0.952 |

## Recall@10 by query type

| query type | hybrid | hybrid+rerank[minilm-l6] | hybrid+rerank[bge-reranker-base] | hybrid+rerank[finetuned] |
|---|---|---|---|---|
| contradiction | 0.929 | 0.929 | 0.929 | 0.929 |
| entity | 1.000 | 1.000 | 1.000 | 1.000 |
| historical | 0.867 | 0.933 | 0.933 | 0.933 |
| injection_probe | 0.900 | 1.000 | 1.000 | 1.000 |
| keyword | 1.000 | 1.000 | 1.000 | 1.000 |
| multi_page | 0.690 | 0.786 | 0.702 | 0.810 |
| nested | 0.786 | 0.964 | 0.893 | 0.964 |
| paraphrase | 0.958 | 0.940 | 0.923 | 0.940 |
| similar_incorrect | 1.000 | 1.000 | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| hybrid+rerank[minilm-l6] vs hybrid | ndcg@10 | 0.790 | 0.862 | +0.072 | [+0.042, +0.102] | yes |
| hybrid+rerank[minilm-l6] vs hybrid | recall@10 | 0.918 | 0.951 | +0.033 | [+0.007, +0.062] | yes |
| hybrid+rerank[minilm-l6] vs hybrid | mrr@10 | 0.796 | 0.876 | +0.080 | [+0.037, +0.123] | yes |
| hybrid+rerank[bge-reranker-base] vs hybrid | ndcg@10 | 0.790 | 0.827 | +0.037 | [+0.002, +0.072] | yes |
| hybrid+rerank[bge-reranker-base] vs hybrid | recall@10 | 0.918 | 0.933 | +0.015 | [-0.010, +0.044] | no |
| hybrid+rerank[bge-reranker-base] vs hybrid | mrr@10 | 0.796 | 0.845 | +0.049 | [+0.001, +0.098] | yes |
| hybrid+rerank[finetuned] vs hybrid | ndcg@10 | 0.790 | 0.873 | +0.083 | [+0.052, +0.114] | yes |
| hybrid+rerank[finetuned] vs hybrid | recall@10 | 0.918 | 0.954 | +0.035 | [+0.010, +0.063] | yes |
| hybrid+rerank[finetuned] vs hybrid | mrr@10 | 0.796 | 0.892 | +0.096 | [+0.053, +0.139] | yes |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | ndcg@10 | 0.862 | 0.873 | +0.011 | [+0.003, +0.020] | yes |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | recall@10 | 0.951 | 0.954 | +0.002 | [+0.000, +0.007] | no |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | mrr@10 | 0.876 | 0.892 | +0.016 | [+0.004, +0.030] | yes |

## Relevant-block displacement by the reranker

| candidate vs baseline | k | queries | up | down | dropped out | entered | queries better | worse | same |
|---|---|---|---|---|---|---|---|---|---|
| hybrid+rerank[minilm-l6] vs hybrid | 10 | 147 | 55 | 30 | 3 | 12 | 53 | 17 | 77 |
| hybrid+rerank[bge-reranker-base] vs hybrid | 10 | 147 | 56 | 38 | 5 | 8 | 45 | 27 | 75 |
| hybrid+rerank[finetuned] vs hybrid | 10 | 147 | 57 | 27 | 2 | 12 | 55 | 14 | 78 |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | 10 | 147 | 16 | 5 | 0 | 1 | 15 | 4 | 128 |

## Abstention probe (top score threshold)

| mode | score | threshold | accuracy | false abstain | false answer | mean top (answerable) | mean top (no answer) |
|---|---|---|---|---|---|---|---|
| hybrid+rerank[minilm-l6] | top rerank score | -4.00 | 0.816 | 0.127 | 0.571 | 2.99 | -3.58 |
| hybrid+rerank[bge-reranker-base] | top rerank score | -4.00 | 0.871 | 0.000 | 1.000 | 0.62 | 0.11 |
| hybrid+rerank[finetuned] | top rerank score | -4.00 | 0.853 | 0.063 | 0.714 | 4.31 | -1.79 |

## Reranker fine-tuning

- ran: **yes** (completed; evaluated on the eval split (never trained on))
- base: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44`
- examples: 255, epochs: 2, seconds: 12.2, final loss: 0.33610579324886203, artifact: `0.1.0`

## Conclusions

- hybrid+rerank[minilm-l6] vs hybrid: nDCG@10 0.790 -> 0.862 (+0.072, 95% CI +0.042 to +0.102); a significant difference.
- hybrid+rerank[bge-reranker-base] vs hybrid: nDCG@10 0.790 -> 0.827 (+0.037, 95% CI +0.002 to +0.072); a significant difference.
- hybrid+rerank[finetuned] vs hybrid: nDCG@10 0.790 -> 0.873 (+0.083, 95% CI +0.052 to +0.114); a significant difference.
- hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6]: nDCG@10 0.862 -> 0.873 (+0.011, 95% CI +0.003 to +0.020); a significant difference.

## Limitations

- The dataset is synthetic and small (about 150 scored queries over 45 pages). Differences of a few points are within noise; see the paired bootstrap intervals.
- Queries were written by the same authors as the pages, so wording overlap is higher than in real workspaces. Absolute numbers are optimistic; use them to compare configurations.
- One workspace, English only, short blocks. Latency numbers of this run come from a small database; see the benchmark report for scale.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
