# Retrieval ablation: lexical, semantic, hybrid RRF, hybrid + Cross-Encoder

- run id: `retrieval-20261218T181257Z-6db8ded`  kind: `retrieval`  created: 2026-12-18 18:12 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `workspace-eval` v1.0.0 (eval, synthetic), 173 queries, 45 pages, 416 blocks, sha256 `fd0505d8a007c639...`
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model reranker: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44` on cpu
- scored_queries: answerable queries only
- database: devasya_tmp_eval
- model_load_seconds: embedding:bge-small=3.8, embedding:all-minilm=0.0, reranker:minilm-l6=0.0

## Results

| mode | recall@5 | recall@10 | mrr@10 | ndcg@10 | precision@5 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|
| lexical | 0.278 | 0.278 | 0.286 | 0.265 | 0.072 | 4.2 | 5.1 |
| semantic | 0.829 | 0.912 | 0.793 | 0.788 | 0.241 | 16.6 | 20.1 |
| hybrid | 0.836 | 0.918 | 0.796 | 0.790 | 0.242 | 20.7 | 23.4 |
| hybrid+rerank | 0.908 | 0.951 | 0.876 | 0.862 | 0.269 | 65.4 | 81.2 |

## nDCG@10 by query type

| query type | lexical | semantic | hybrid | hybrid+rerank |
|---|---|---|---|---|
| contradiction | 0.177 | 0.749 | 0.730 | 0.803 |
| entity | 0.779 | 0.882 | 0.912 | 0.897 |
| historical | 0.133 | 0.567 | 0.567 | 0.792 |
| injection_probe | 0.000 | 0.750 | 0.750 | 0.934 |
| keyword | 0.690 | 0.961 | 0.966 | 0.966 |
| multi_page | 0.000 | 0.678 | 0.678 | 0.791 |
| nested | 0.177 | 0.690 | 0.690 | 0.781 |
| paraphrase | 0.010 | 0.759 | 0.759 | 0.828 |
| similar_incorrect | 0.158 | 0.909 | 0.909 | 0.952 |

## Recall@10 by query type

| query type | lexical | semantic | hybrid | hybrid+rerank |
|---|---|---|---|---|
| contradiction | 0.238 | 0.929 | 0.929 | 0.929 |
| entity | 0.875 | 0.938 | 1.000 | 1.000 |
| historical | 0.133 | 0.867 | 0.867 | 0.933 |
| injection_probe | 0.000 | 0.900 | 0.900 | 1.000 |
| keyword | 0.688 | 1.000 | 1.000 | 1.000 |
| multi_page | 0.000 | 0.690 | 0.690 | 0.786 |
| nested | 0.107 | 0.786 | 0.786 | 0.964 |
| paraphrase | 0.018 | 0.958 | 0.958 | 0.940 |
| similar_incorrect | 0.176 | 1.000 | 1.000 | 1.000 |

## Paired comparisons (95% bootstrap CI over queries)

| candidate vs baseline | metric | baseline | candidate | delta | 95% CI | sig. |
|---|---|---|---|---|---|---|
| hybrid vs lexical | ndcg@10 | 0.265 | 0.790 | +0.525 | [+0.459, +0.596] | yes |
| hybrid vs lexical | recall@10 | 0.278 | 0.918 | +0.641 | [+0.567, +0.714] | yes |
| hybrid vs lexical | mrr@10 | 0.286 | 0.796 | +0.510 | [+0.438, +0.587] | yes |
| hybrid vs semantic | ndcg@10 | 0.788 | 0.790 | +0.002 | [-0.007, +0.013] | no |
| hybrid vs semantic | recall@10 | 0.912 | 0.918 | +0.007 | [+0.000, +0.020] | no |
| hybrid vs semantic | mrr@10 | 0.793 | 0.796 | +0.003 | [-0.007, +0.015] | no |
| hybrid+rerank vs hybrid | ndcg@10 | 0.790 | 0.862 | +0.072 | [+0.042, +0.102] | yes |
| hybrid+rerank vs hybrid | recall@10 | 0.918 | 0.951 | +0.033 | [+0.007, +0.062] | yes |
| hybrid+rerank vs hybrid | mrr@10 | 0.796 | 0.876 | +0.080 | [+0.037, +0.123] | yes |

## Relevant-block displacement by the reranker

| candidate vs baseline | k | queries | up | down | dropped out | entered | queries better | worse | same |
|---|---|---|---|---|---|---|---|---|---|
| hybrid+rerank vs hybrid | 10 | 147 | 55 | 30 | 3 | 12 | 53 | 17 | 77 |

## Abstention probe (top score threshold)

| mode | score | threshold | accuracy | false abstain | false answer | mean top (answerable) | mean top (no answer) |
|---|---|---|---|---|---|---|---|
| hybrid+rerank | top rerank score | -4.00 | 0.816 | 0.127 | 0.571 | 2.99 | -3.58 |

## Conclusions

- hybrid vs lexical: nDCG@10 0.265 -> 0.790 (+0.525, 95% CI +0.459 to +0.596); a significant difference.
- hybrid vs semantic: nDCG@10 0.788 -> 0.790 (+0.002, 95% CI -0.007 to +0.013); no significant difference.
- hybrid+rerank vs hybrid: nDCG@10 0.790 -> 0.862 (+0.072, 95% CI +0.042 to +0.102); a significant difference.

## Limitations

- The dataset is synthetic and small (about 150 scored queries over 45 pages). Differences of a few points are within noise; see the paired bootstrap intervals.
- Queries were written by the same authors as the pages, so wording overlap is higher than in real workspaces. Absolute numbers are optimistic; use them to compare configurations.
- One workspace, English only, short blocks. Latency numbers of this run come from a small database; see the benchmark report for scale.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
