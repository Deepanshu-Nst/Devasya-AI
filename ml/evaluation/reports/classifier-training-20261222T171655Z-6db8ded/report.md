# Content-type classifier fine-tuning content-type-minilm 0.1.0

- run id: `classifier-training-20261222T171655Z-6db8ded`  kind: `classifier_training`  created: 2026-12-22 17:16 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 0; candidates: lexical 0, semantic 0, rerank 0; RRF k=0
- model base: `sentence-transformers/all-MiniLM-L6-v2` @ `1110a243fdf4` on cpu
- dataset: content-types v1.0.0 (synthetic, template-disjoint)
- dataset_manifest_sha256: 6bc37f1bbc0b2089133e0cefb65c2e38ac590b63092deac06a16f57918e0340d
- train_examples: 1408
- validation_examples: 273
- architecture: encoder + mean pooling + dropout + linear head, cross-entropy
- best_epoch: 4

## Classifier fine-tuning

- ran: **yes** (completed)
- base: `sentence-transformers/all-MiniLM-L6-v2` @ `1110a243fdf4`
- examples: 1408, epochs: 6, seconds: 90.7, final loss: 0.0006, artifact: `0.1.0`

## Summary

| metric | value |
|---|---|
| artifact | artifacts/classification/0.1.0 |
| best_epoch | 4.000 |
| val_macro_f1 | 0.819 |
| val_accuracy | 0.821 |

## Details

### per_epoch

|  | train_loss | val_macro_f1 | val_accuracy | seconds |
|---|---|---|---|---|
| epoch 1 | 1.315 | 0.769 | 0.773 | 22.501 |
| epoch 2 | 0.009 | 0.806 | 0.809 | 16.715 |
| epoch 3 | 0.001 | 0.797 | 0.802 | 12.138 |
| epoch 4 | 0.001 | 0.819 | 0.821 | 12.236 |
| epoch 5 | 0.001 | 0.806 | 0.809 | 13.153 |
| epoch 6 | 0.001 | 0.806 | 0.809 | 13.413 |

## Limitations

- Synthetic template data; validation templates are disjoint from training templates but share slot vocabularies.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
