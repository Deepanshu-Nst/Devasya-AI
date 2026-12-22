# Reranker comparison on hybrid candidates

- run id: `reranker-20261218T190313Z-6db8ded`  kind: `reranker`  created: 2026-12-18 19:03 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `workspace-eval` v1.0.0 (eval, synthetic), 173 queries, 45 pages, 416 blocks, sha256 `fd0505d8a007c639...`
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model reranker:minilm-l6: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44` on cpu
- model reranker:bge-reranker-base: `BAAI/bge-reranker-base` @ `2cfc18c9415c` on cpu
- model reranker:finetuned: `artifact:reranking/0.1.0` @ `000000000000` on cpu
- database: devasya_tmp_eval
- model_load_seconds: embedding:bge-small=3.9, embedding:all-minilm=0.0, reranker:minilm-l6=0.1, reranker:bge-reranker-base=1.0, reranker:finetuned=0.0

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| hybrid | 0.827 | 0.905 | 0.764 | 0.764 | 0.246 | 21.0 | 25.2 |
| hybrid+rerank[minilm-l6] | 0.914 | 0.960 | 0.881 | 0.869 | 0.271 | 68.6 | 87.1 |
| hybrid+rerank[bge-reranker-base] | 0.907 | 0.932 | 0.860 | 0.843 | 0.268 | 354.5 | 417.9 |
| hybrid+rerank[finetuned] | 0.923 | 0.963 | 0.901 | 0.882 | 0.275 | 67.0 | 78.6 |

## nDCG@10 by query type

| query type | hybrid | hybrid+rerank[minilm-l6] | hybrid+rerank[bge-reranker-base] | hybrid+rerank[finetuned] |
|---|---|---|---|---|
| contradiction | 0.747 | 0.803 | 0.811 | 0.817 |
| entity | 0.904 | 0.897 | 0.881 | 0.884 |
| historical | 0.663 | 0.834 | 0.860 | 0.865 |
| injection_probe | 0.589 | 0.873 | 0.861 | 0.873 |
| keyword | 0.941 | 0.966 | 0.947 | 0.966 |
| multi_page | 0.695 | 0.812 | 0.747 | 0.838 |
| nested | 0.730 | 0.838 | 0.836 | 0.837 |
| paraphrase | 0.600 | 0.815 | 0.756 | 0.856 |
| similar_incorrect | 0.891 | 0.952 | 0.894 | 0.952 |

## Recall@10 by query type

| query type | hybrid | hybrid+rerank[minilm-l6] | hybrid+rerank[bge-reranker-base] | hybrid+rerank[finetuned] |
|---|---|---|---|---|
| contradiction | 0.929 | 0.929 | 0.929 | 0.929 |
| entity | 1.000 | 1.000 | 1.000 | 1.000 |
| historical | 0.833 | 1.000 | 1.000 | 1.000 |
| injection_probe | 0.733 | 0.900 | 0.900 | 0.900 |
| keyword | 1.000 | 1.000 | 1.000 | 1.000 |
| multi_page | 0.750 | 0.810 | 0.726 | 0.833 |
| nested | 0.857 | 1.000 | 0.857 | 1.000 |
| paraphrase | 0.869 | 0.940 | 0.905 | 0.940 |
| similar_incorrect | 1.000 | 1.000 | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| hybrid+rerank[minilm-l6] vs hybrid | ndcg@10 | 0.764 | 0.869 | +0.105 | [+0.069, +0.141] | yes |
| hybrid+rerank[minilm-l6] vs hybrid | recall@10 | 0.905 | 0.960 | +0.056 | [+0.024, +0.091] | yes |
| hybrid+rerank[minilm-l6] vs hybrid | mrr@10 | 0.764 | 0.881 | +0.116 | [+0.072, +0.163] | yes |
| hybrid+rerank[bge-reranker-base] vs hybrid | ndcg@10 | 0.764 | 0.843 | +0.079 | [+0.040, +0.121] | yes |
| hybrid+rerank[bge-reranker-base] vs hybrid | recall@10 | 0.905 | 0.932 | +0.027 | [-0.007, +0.063] | no |
| hybrid+rerank[bge-reranker-base] vs hybrid | mrr@10 | 0.764 | 0.860 | +0.095 | [+0.045, +0.145] | yes |
| hybrid+rerank[finetuned] vs hybrid | ndcg@10 | 0.764 | 0.882 | +0.119 | [+0.081, +0.156] | yes |
| hybrid+rerank[finetuned] vs hybrid | recall@10 | 0.905 | 0.963 | +0.058 | [+0.027, +0.093] | yes |
| hybrid+rerank[finetuned] vs hybrid | mrr@10 | 0.764 | 0.901 | +0.137 | [+0.090, +0.185] | yes |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | ndcg@10 | 0.869 | 0.882 | +0.013 | [+0.004, +0.024] | yes |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | recall@10 | 0.960 | 0.963 | +0.002 | [+0.000, +0.007] | no |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | mrr@10 | 0.881 | 0.901 | +0.020 | [+0.007, +0.036] | yes |

## Relevant-block displacement by the reranker

| candidate vs baseline | k | queries | up | down | dropped out | entered | queries better | worse | same |
|---|---|---|---|---|---|---|---|---|---|
| hybrid+rerank[minilm-l6] vs hybrid | 10 | 147 | 66 | 34 | 1 | 14 | 63 | 17 | 67 |
| hybrid+rerank[bge-reranker-base] vs hybrid | 10 | 147 | 54 | 35 | 6 | 11 | 53 | 26 | 68 |
| hybrid+rerank[finetuned] vs hybrid | 10 | 147 | 69 | 33 | 0 | 14 | 65 | 15 | 67 |
| hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6] | 10 | 147 | 17 | 4 | 0 | 1 | 16 | 3 | 128 |

## Abstention probe (top score threshold)

| mode | score | threshold | accuracy | false abstain | false answer | mean top (answerable) | mean top (no answer) |
|---|---|---|---|---|---|---|---|
| hybrid+rerank[minilm-l6] | top rerank score | -4.00 | 0.816 | 0.127 | 0.571 | 3.01 | -3.58 |
| hybrid+rerank[bge-reranker-base] | top rerank score | -4.00 | 0.871 | 0.000 | 1.000 | 0.62 | 0.11 |
| hybrid+rerank[finetuned] | top rerank score | -4.00 | 0.853 | 0.063 | 0.714 | 4.33 | -1.79 |

## Reranker fine-tuning

- ran: **yes** (completed; evaluated on the eval split (never trained on))
- base: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44`
- examples: 255, epochs: 2, seconds: 12.2, final loss: 0.33610579324886203, artifact: `0.1.0`

## Conclusions

- hybrid+rerank[minilm-l6] vs hybrid: nDCG@10 0.764 -> 0.869 (+0.105, 95% CI +0.069 to +0.141); a significant difference.
- hybrid+rerank[bge-reranker-base] vs hybrid: nDCG@10 0.764 -> 0.843 (+0.079, 95% CI +0.040 to +0.121); a significant difference.
- hybrid+rerank[finetuned] vs hybrid: nDCG@10 0.764 -> 0.882 (+0.119, 95% CI +0.081 to +0.156); a significant difference.
- hybrid+rerank[finetuned] vs hybrid+rerank[minilm-l6]: nDCG@10 0.869 -> 0.882 (+0.013, 95% CI +0.004 to +0.024); a significant difference.

## Limitations

- The dataset is synthetic and small (about 150 scored queries over 45 pages). Differences of a few points are within noise; see the paired bootstrap intervals.
- Queries were written by the same authors as the pages, so wording overlap is higher than in real workspaces. Absolute numbers are optimistic; use them to compare configurations.
- One workspace, English only, short blocks. Latency numbers of this run come from a small database; see the benchmark report for scale.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
