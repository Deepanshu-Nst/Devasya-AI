# Embedding fine-tuning bge-small-lumora 0.1.0

- run id: `embedding-training-20261222T170652Z-6db8ded`  kind: `embedding_training`  created: 2026-12-22 17:06 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 0, semantic 0, rerank 0; RRF k=0
- dataset: `workspace-eval` v1.0.0 (train, synthetic), 59 queries, 13 pages, 82 blocks, sha256 `75235334f283e0bb...`
- model base: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- objective: MultipleNegativesRankingLoss (in-batch + mined hard negatives)
- pairs: 153 (query 51, heading 51, keywords 51)
- fit_queries: 43
- held_out_queries: 10
- best_epoch: 3

## Embedding fine-tuning

- ran: **yes** (completed)
- base: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e`
- examples: 153, epochs: 3, seconds: 19.0, final loss: 0.5336, artifact: `0.1.0`

## Summary

| metric | value |
|---|---|
| artifact | artifacts/embeddings/0.1.0 |
| val_ndcg@10_before | 0.899 |
| val_mrr@10_before | 0.867 |
| val_recall@10_before | 1.000 |
| val_ndcg@10_after | 0.913 |
| val_mrr@10_after | 0.883 |
| val_recall@10_after | 1.000 |

## Details

### per_epoch

|  | loss | val_ndcg@10 | val_mrr@10 | val_recall@10 | seconds |
|---|---|---|---|---|---|
| epoch 1 | 0.945 | 0.899 | 0.867 | 1.000 | 6.268 |
| epoch 2 | 0.620 | 0.906 | 0.875 | 1.000 | 7.229 |
| epoch 3 | 0.534 | 0.913 | 0.883 | 1.000 | 5.526 |

### pairs_by_kind

| key | value |
|---|---|
| query | 51 |
| heading | 51 |
| keywords | 51 |

## Limitations

- Validation uses held-out TRAIN-split queries over the TRAIN corpus (13 pages); the eval split is evaluated separately (embeddings_eval).
- Synthetic heading/keyword queries are generated from TRAIN pages by rule, not written by people.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
