# Bi-Encoder: base bge-small-en-v1.5 vs fine-tuned bge-small-lumora@0.1.0

- run id: `embedding-finetune-20261222T170741Z-6db8ded`  kind: `embedding`  created: 2026-12-22 17:07 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 0, semantic 416, rerank 0; RRF k=0
- dataset: `workspace-eval` v1.0.0 (eval, synthetic), 173 queries, 45 pages, 416 blocks, sha256 `fd0505d8a007c639...`
- model embedding:base: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model embedding:finetuned: `bge-small-lumora@0.1.0` @ `b8c98441135b` on cpu
- retrieval: exact cosine over all eval blocks (no ANN index, no database)
- artifact: artifacts/embeddings/0.1.0
- artifact_dataset: 1.0.0-train
- latency: per query: query embedding + exact search, one query at a time

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | precision@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| dense[BAAI/bge-small-en-v1.5] | 0.829 | 0.912 | 0.792 | 0.787 | 0.241 | 0.137 | 8.0 | 13.0 |
| dense[bge-small-lumora@0.1.0] | 0.872 | 0.919 | 0.835 | 0.812 | 0.254 | 0.138 | 6.4 | 8.3 |

## nDCG@10 by query type

| query type | dense[BAAI/bge-small-en-v1.5] | dense[bge-small-lumora@0.1.0] |
|---|---|---|
| contradiction | 0.749 | 0.758 |
| entity | 0.882 | 0.877 |
| historical | 0.567 | 0.616 |
| injection_probe | 0.750 | 0.735 |
| keyword | 0.961 | 0.967 |
| multi_page | 0.678 | 0.744 |
| nested | 0.690 | 0.695 |
| paraphrase | 0.759 | 0.800 |
| similar_incorrect | 0.909 | 0.949 |

## Recall@10 by query type

| query type | dense[BAAI/bge-small-en-v1.5] | dense[bge-small-lumora@0.1.0] |
|---|---|---|
| contradiction | 0.929 | 0.893 |
| entity | 0.938 | 1.000 |
| historical | 0.867 | 0.867 |
| injection_probe | 0.900 | 0.900 |
| keyword | 1.000 | 1.000 |
| multi_page | 0.691 | 0.738 |
| nested | 0.786 | 0.821 |
| paraphrase | 0.958 | 0.941 |
| similar_incorrect | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| dense[bge-small-lumora@0.1.0] vs dense[BAAI/bge-small-en-v1.5] | ndcg@10 | 0.787 | 0.812 | +0.025 | [+0.006, +0.045] | yes |
| dense[bge-small-lumora@0.1.0] vs dense[BAAI/bge-small-en-v1.5] | recall@10 | 0.912 | 0.919 | +0.008 | [-0.009, +0.028] | no |
| dense[bge-small-lumora@0.1.0] vs dense[BAAI/bge-small-en-v1.5] | mrr@10 | 0.792 | 0.835 | +0.042 | [+0.014, +0.074] | yes |
| dense[bge-small-lumora@0.1.0] vs dense[BAAI/bge-small-en-v1.5] | precision@5 | 0.241 | 0.254 | +0.014 | [+0.004, +0.023] | yes |

## Conclusions

- On 147 answerable eval queries the fine-tuned model improves nDCG@10 (0.787 -> 0.812, delta +0.025, 95% CI [+0.006, +0.045]); 39 queries better, 16 worse.

## Limitations

- Synthetic workspace (45 eval pages, 416 blocks); the TRAIN split has only 13 pages.
- Dense-only exact search; the production path adds lexical RRF and a reranker.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
