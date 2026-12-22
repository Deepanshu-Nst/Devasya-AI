# Reranker fine-tuning reranker-minilm-l6-lumora 0.1.0

- run id: `reranker-training-20261218T181222Z-6db8ded`  kind: `reranker_training`  created: 2026-12-18 18:12 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2`; hardware: Apple M3, 8 GB unified memory; macOS; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 0, semantic 0, rerank 0; RRF k=0
- model base: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44` on cpu
- train_dataset_sha256: 75235334f283e0bbecddd0e50f92f88a25f259e6e90427283ac78fd63887d6d1
- fit_queries: 43
- held_out_queries: 10
- examples: 255
- epoch_losses: 0.4503, 0.3361
- before val_mrr@10: 0.845
- before val_ndcg@10: 0.882
- before val_queries: 10.000
- after val_mrr@10: 0.845
- after val_ndcg@10: 0.882
- after val_queries: 10.000

## Reranker fine-tuning

- ran: **yes** (completed)
- base: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44`
- examples: 255, epochs: 2, seconds: 12.2, final loss: 0.3361, artifact: `0.1.0`

## Limitations

- Validation uses held-out TRAIN-split queries over the TRAIN corpus; the eval split is evaluated separately.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
