# Embedding comparison: bge-small-en-v1.5 vs all-MiniLM-L6-v2

- run id: `embedding-20261218T181314Z-6db8ded`  kind: `embedding`  created: 2026-12-18 18:13 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `workspace-eval` v1.0.0 (eval, synthetic), 173 queries, 45 pages, 416 blocks, sha256 `fd0505d8a007c639...`
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model embedding: `sentence-transformers/all-MiniLM-L6-v2` @ `1110a243fdf4` on cpu
- table: block_embeddings (384 dimensions, separate model_key per model)
- database: devasya_tmp_eval
- model_load_seconds: embedding:bge-small=3.8, embedding:all-minilm=0.0, reranker:minilm-l6=0.0

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| semantic[bge-small-en-v1.5] | 0.829 | 0.912 | 0.793 | 0.788 | 0.241 | 18.6 | 20.6 |
| hybrid[bge-small-en-v1.5] | 0.836 | 0.918 | 0.796 | 0.790 | 0.242 | 21.1 | 24.2 |
| semantic[all-MiniLM-L6-v2] | 0.766 | 0.884 | 0.701 | 0.714 | 0.220 | 14.3 | 19.1 |
| hybrid[all-MiniLM-L6-v2] | 0.799 | 0.890 | 0.733 | 0.737 | 0.230 | 24.2 | 57.1 |

## nDCG@10 by query type

| query type | semantic[bge-small-en-v1.5] | hybrid[bge-small-en-v1.5] | semantic[all-MiniLM-L6-v2] | hybrid[all-MiniLM-L6-v2] |
|---|---|---|---|---|
| contradiction | 0.749 | 0.730 | 0.747 | 0.753 |
| entity | 0.882 | 0.912 | 0.694 | 0.842 |
| historical | 0.567 | 0.567 | 0.482 | 0.520 |
| injection_probe | 0.750 | 0.750 | 0.787 | 0.787 |
| keyword | 0.961 | 0.966 | 0.930 | 0.946 |
| multi_page | 0.678 | 0.678 | 0.547 | 0.547 |
| nested | 0.690 | 0.690 | 0.593 | 0.593 |
| paraphrase | 0.759 | 0.759 | 0.715 | 0.715 |
| similar_incorrect | 0.909 | 0.909 | 0.821 | 0.816 |

## Recall@10 by query type

| query type | semantic[bge-small-en-v1.5] | hybrid[bge-small-en-v1.5] | semantic[all-MiniLM-L6-v2] | hybrid[all-MiniLM-L6-v2] |
|---|---|---|---|---|
| contradiction | 0.929 | 0.929 | 0.845 | 0.869 |
| entity | 0.938 | 1.000 | 0.969 | 1.000 |
| historical | 0.867 | 0.867 | 0.800 | 0.800 |
| injection_probe | 0.900 | 0.900 | 0.900 | 0.900 |
| keyword | 1.000 | 1.000 | 1.000 | 1.000 |
| multi_page | 0.690 | 0.690 | 0.679 | 0.679 |
| nested | 0.786 | 0.786 | 0.750 | 0.750 |
| paraphrase | 0.958 | 0.958 | 0.899 | 0.899 |
| similar_incorrect | 1.000 | 1.000 | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| semantic[all-MiniLM-L6-v2] vs semantic[bge-small-en-v1.5] | ndcg@10 | 0.788 | 0.714 | -0.073 | [-0.109, -0.036] | yes |
| semantic[all-MiniLM-L6-v2] vs semantic[bge-small-en-v1.5] | recall@10 | 0.912 | 0.884 | -0.027 | [-0.060, +0.006] | no |
| semantic[all-MiniLM-L6-v2] vs semantic[bge-small-en-v1.5] | mrr@10 | 0.793 | 0.701 | -0.091 | [-0.140, -0.043] | yes |
| hybrid[all-MiniLM-L6-v2] vs hybrid[bge-small-en-v1.5] | ndcg@10 | 0.790 | 0.737 | -0.053 | [-0.085, -0.020] | yes |
| hybrid[all-MiniLM-L6-v2] vs hybrid[bge-small-en-v1.5] | recall@10 | 0.918 | 0.890 | -0.028 | [-0.058, -0.002] | yes |
| hybrid[all-MiniLM-L6-v2] vs hybrid[bge-small-en-v1.5] | mrr@10 | 0.796 | 0.733 | -0.063 | [-0.107, -0.018] | yes |

## Conclusions

- semantic[all-MiniLM-L6-v2] vs semantic[bge-small-en-v1.5]: nDCG@10 0.788 -> 0.714 (-0.073, 95% CI -0.109 to -0.036); a significant difference.
- hybrid[all-MiniLM-L6-v2] vs hybrid[bge-small-en-v1.5]: nDCG@10 0.790 -> 0.737 (-0.053, 95% CI -0.085 to -0.020); a significant difference.

## Limitations

- The dataset is synthetic and small (about 150 scored queries over 45 pages). Differences of a few points are within noise; see the paired bootstrap intervals.
- Queries were written by the same authors as the pages, so wording overlap is higher than in real workspaces. Absolute numbers are optimistic; use them to compare configurations.
- One workspace, English only, short blocks. Latency numbers of this run come from a small database; see the benchmark report for scale.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
