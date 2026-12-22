# Reranker comparison on hybrid candidates

- run id: `reranker-20261222T173033Z-6db8ded`  kind: `reranker`  created: 2026-12-22 17:30 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `workspace-eval` v1.0.0 (eval, synthetic), 173 queries, 45 pages, 416 blocks, sha256 `fd0505d8a007c639...`
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model reranker:minilm-l6: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44` on cpu
- model reranker:bge-reranker-base: `BAAI/bge-reranker-base` @ `2cfc18c9415c` on cpu
- model reranker:finetuned: `artifact:reranking/0.1.0` @ `000000000000` on cpu
- database: devasya_tmp_mlrerank
- model_load_seconds: embedding:bge-small=3.7, reranker:minilm-l6=0.0, reranker:bge-reranker-base=1.1, reranker:finetuned=0.0

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | precision@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| hybrid | 0.829 | 0.892 | 0.772 | 0.761 | 0.245 | 0.133 | 81.3 | 94.1 |
| hybrid+rerank[minilm-l6] | 0.907 | 0.954 | 0.874 | 0.862 | 0.269 | 0.144 | 79.8 | 132.7 |
| hybrid+rerank[bge-reranker-base] | 0.900 | 0.925 | 0.853 | 0.836 | 0.267 | 0.139 | 374.9 | 460.8 |
| hybrid+rerank[finetuned] | 0.916 | 0.956 | 0.894 | 0.876 | 0.273 | 0.145 | 70.7 | 86.6 |

## nDCG@10 by query type

| query type | hybrid | hybrid+rerank[minilm-l6] | hybrid+rerank[bge-reranker-base] | hybrid+rerank[finetuned] |
|---|---|---|---|---|
| contradiction | 0.780 | 0.803 | 0.811 | 0.817 |
| entity | 0.885 | 0.897 | 0.881 | 0.884 |
| historical | 0.635 | 0.834 | 0.860 | 0.865 |
| injection_probe | 0.656 | 0.873 | 0.861 | 0.873 |
| keyword | 0.946 | 0.966 | 0.947 | 0.966 |
| multi_page | 0.676 | 0.812 | 0.747 | 0.838 |
| nested | 0.697 | 0.838 | 0.836 | 0.837 |
| paraphrase | 0.603 | 0.779 | 0.720 | 0.820 |
| similar_incorrect | 0.891 | 0.952 | 0.894 | 0.952 |

## Recall@10 by query type

| query type | hybrid | hybrid+rerank[minilm-l6] | hybrid+rerank[bge-reranker-base] | hybrid+rerank[finetuned] |
|---|---|---|---|---|
| contradiction | 0.929 | 0.929 | 0.929 | 0.929 |
| entity | 1.000 | 1.000 | 1.000 | 1.000 |
| historical | 0.800 | 1.000 | 1.000 | 1.000 |
| injection_probe | 0.733 | 0.900 | 0.900 | 0.900 |
| keyword | 1.000 | 1.000 | 1.000 | 1.000 |
| multi_page | 0.714 | 0.810 | 0.726 | 0.833 |
| nested | 0.857 | 1.000 | 0.857 | 1.000 |
| paraphrase | 0.839 | 0.905 | 0.869 | 0.905 |
| similar_incorrect | 1.000 | 1.000 | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| hybrid+rerank[minilm-l6] vs hybrid | ndcg@10 | 0.761 | 0.862 | +0.101 | [+0.065, +0.136] | yes |
| hybrid+rerank[minilm-l6] vs hybrid | recall@10 | 0.892 | 0.954 | +0.061 | [+0.031, +0.096] | yes |
| hybrid+rerank[minilm-l6] vs hybrid | mrr@10 | 0.772 | 0.874 | +0.102 | [+0.057, +0.151] | yes |
| hybrid+rerank[bge-reranker-base] vs hybrid | ndcg@10 | 0.761 | 0.836 | +0.075 | [+0.038, +0.114] | yes |
| hybrid+rerank[bge-reranker-base] vs hybrid | recall@10 | 0.892 | 0.925 | +0.033 | [+0.003, +0.065] | yes |
| hybrid+rerank[bge-reranker-base] vs hybrid | mrr@10 | 0.772 | 0.853 | +0.081 | [+0.034, +0.129] | yes |
| hybrid+rerank[finetuned] vs hybrid | ndcg@10 | 0.761 | 0.876 | +0.115 | [+0.078, +0.151] | yes |
| hybrid+rerank[finetuned] vs hybrid | recall@10 | 0.892 | 0.956 | +0.063 | [+0.033, +0.096] | yes |
| hybrid+rerank[finetuned] vs hybrid | mrr@10 | 0.772 | 0.894 | +0.123 | [+0.075, +0.171] | yes |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | ndcg@10 | 0.862 | 0.876 | +0.013 | [+0.004, +0.024] | yes |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | recall@10 | 0.954 | 0.956 | +0.002 | [+0.000, +0.007] | no |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | mrr@10 | 0.874 | 0.894 | +0.020 | [+0.007, +0.036] | yes |

## Relevant-block displacement by the reranker

| candidate vs baseline | k | queries | up | down | dropped out | entered | queries better | worse | same |
|---|---|---|---|---|---|---|---|---|---|
| hybrid+rerank[minilm-l6] vs hybrid | 10 | 147 | 61 | 34 | 1 | 17 | 60 | 16 | 71 |
| hybrid+rerank[bge-reranker-base] vs hybrid | 10 | 147 | 58 | 37 | 4 | 12 | 54 | 22 | 71 |
| hybrid+rerank[finetuned] vs hybrid | 10 | 147 | 61 | 30 | 0 | 17 | 61 | 13 | 73 |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | 10 | 147 | 17 | 4 | 0 | 1 | 16 | 3 | 128 |

## Abstention probe (top score threshold)

| mode | score | threshold | accuracy | false abstain | false answer | mean top (answerable) | mean top (no answer) |
|---|---|---|---|---|---|---|---|
| hybrid+rerank[minilm-l6] | top rerank score | -4.00 | 0.810 | 0.134 | 0.571 | 2.96 | -3.58 |
| hybrid+rerank[bge-reranker-base] | top rerank score | -4.00 | 0.871 | 0.000 | 1.000 | 0.62 | 0.11 |
| hybrid+rerank[finetuned] | top rerank score | -4.00 | 0.847 | 0.070 | 0.714 | 4.28 | -1.79 |

## Training

- ran: **yes** (completed; evaluated on the eval split (never trained on))
- base: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44`
- examples: 255, epochs: 2, seconds: 12.2, final loss: 0.33610579324886203, artifact: `0.1.0`

## Conclusions

- hybrid+rerank[minilm-l6] vs hybrid: nDCG@10 0.761 -> 0.862 (+0.101, 95% CI +0.065 to +0.136); a significant difference.
- hybrid+rerank[bge-reranker-base] vs hybrid: nDCG@10 0.761 -> 0.836 (+0.075, 95% CI +0.038 to +0.114); a significant difference.
- hybrid+rerank[finetuned] vs hybrid: nDCG@10 0.761 -> 0.876 (+0.115, 95% CI +0.078 to +0.151); a significant difference.
- hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6]: nDCG@10 0.862 -> 0.876 (+0.013, 95% CI +0.004 to +0.024); a significant difference.

## Limitations

- The dataset is synthetic and small (about 150 scored queries over 45 pages). Differences of a few points are within noise; see the paired bootstrap intervals.
- Queries were written by the same authors as the pages, so wording overlap is higher than in real workspaces. Absolute numbers are optimistic; use them to compare configurations.
- One workspace, English only, short blocks. Latency numbers of this run come from a small database; see the benchmark report for scale.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
