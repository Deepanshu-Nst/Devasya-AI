# Embedding comparison: bge-small-en-v1.5 vs all-MiniLM-L6-v2

- run id: `embedding-20261218T190141Z-6db8ded`  kind: `embedding`  created: 2026-12-18 19:01 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `workspace-eval` v1.0.0 (eval, synthetic), 173 queries, 45 pages, 416 blocks, sha256 `fd0505d8a007c639...`
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model embedding: `sentence-transformers/all-MiniLM-L6-v2` @ `1110a243fdf4` on cpu
- table: block_embeddings (384 dimensions, separate model_key per model)
- database: devasya_tmp_eval
- model_load_seconds: embedding:bge-small=3.9, embedding:all-minilm=0.0, reranker:minilm-l6=0.0

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| semantic[bge-small-en-v1.5] | 0.829 | 0.912 | 0.793 | 0.788 | 0.241 | 15.6 | 17.8 |
| hybrid[bge-small-en-v1.5] | 0.827 | 0.905 | 0.764 | 0.764 | 0.246 | 20.0 | 22.7 |
| semantic[all-MiniLM-L6-v2] | 0.766 | 0.884 | 0.701 | 0.714 | 0.220 | 13.0 | 14.2 |
| hybrid[all-MiniLM-L6-v2] | 0.849 | 0.905 | 0.736 | 0.745 | 0.248 | 17.7 | 19.8 |

## nDCG@10 by query type

| query type | semantic[bge-small-en-v1.5] | hybrid[bge-small-en-v1.5] | semantic[all-MiniLM-L6-v2] | hybrid[all-MiniLM-L6-v2] |
|---|---|---|---|---|
| contradiction | 0.749 | 0.747 | 0.747 | 0.762 |
| entity | 0.882 | 0.904 | 0.694 | 0.842 |
| historical | 0.567 | 0.663 | 0.482 | 0.640 |
| injection_probe | 0.750 | 0.589 | 0.787 | 0.589 |
| keyword | 0.961 | 0.941 | 0.930 | 0.921 |
| multi_page | 0.678 | 0.695 | 0.547 | 0.631 |
| nested | 0.690 | 0.730 | 0.593 | 0.716 |
| paraphrase | 0.759 | 0.600 | 0.715 | 0.617 |
| similar_incorrect | 0.909 | 0.891 | 0.821 | 0.861 |

## Recall@10 by query type

| query type | semantic[bge-small-en-v1.5] | hybrid[bge-small-en-v1.5] | semantic[all-MiniLM-L6-v2] | hybrid[all-MiniLM-L6-v2] |
|---|---|---|---|---|
| contradiction | 0.929 | 0.929 | 0.845 | 0.929 |
| entity | 0.938 | 1.000 | 0.969 | 1.000 |
| historical | 0.867 | 0.833 | 0.800 | 0.867 |
| injection_probe | 0.900 | 0.733 | 0.900 | 0.733 |
| keyword | 1.000 | 1.000 | 1.000 | 1.000 |
| multi_page | 0.690 | 0.750 | 0.679 | 0.750 |
| nested | 0.786 | 0.857 | 0.750 | 0.857 |
| paraphrase | 0.958 | 0.869 | 0.899 | 0.851 |
| similar_incorrect | 1.000 | 1.000 | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| semantic[all-MiniLM-L6-v2] vs semantic[bge-small-en-v1.5] | ndcg@10 | 0.788 | 0.714 | -0.073 | [-0.109, -0.036] | yes |
| semantic[all-MiniLM-L6-v2] vs semantic[bge-small-en-v1.5] | recall@10 | 0.912 | 0.884 | -0.027 | [-0.060, +0.006] | no |
| semantic[all-MiniLM-L6-v2] vs semantic[bge-small-en-v1.5] | mrr@10 | 0.793 | 0.701 | -0.091 | [-0.140, -0.043] | yes |
| hybrid[all-MiniLM-L6-v2] vs hybrid[bge-small-en-v1.5] | ndcg@10 | 0.764 | 0.745 | -0.019 | [-0.038, +0.001] | no |
| hybrid[all-MiniLM-L6-v2] vs hybrid[bge-small-en-v1.5] | recall@10 | 0.905 | 0.905 | +0.000 | [-0.017, +0.020] | no |
| hybrid[all-MiniLM-L6-v2] vs hybrid[bge-small-en-v1.5] | mrr@10 | 0.764 | 0.736 | -0.028 | [-0.058, -0.000] | yes |

## Conclusions

- semantic[all-MiniLM-L6-v2] vs semantic[bge-small-en-v1.5]: nDCG@10 0.788 -> 0.714 (-0.073, 95% CI -0.109 to -0.036); a significant difference.
- hybrid[all-MiniLM-L6-v2] vs hybrid[bge-small-en-v1.5]: nDCG@10 0.764 -> 0.745 (-0.019, 95% CI -0.038 to +0.001); no significant difference.

## Limitations

- The dataset is synthetic and small (about 150 scored queries over 45 pages). Differences of a few points are within noise; see the paired bootstrap intervals.
- Queries were written by the same authors as the pages, so wording overlap is higher than in real workspaces. Absolute numbers are optimistic; use them to compare configurations.
- One workspace, English only, short blocks. Latency numbers of this run come from a small database; see the benchmark report for scale.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
