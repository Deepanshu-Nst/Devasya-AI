# Content-type classifier content-type-minilm@0.1.0: test and OOD evaluation

- run id: `classifier-20261222T173115Z-6db8ded`  kind: `classifier`  created: 2026-12-22 17:31 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 0; candidates: lexical 0, semantic 0, rerank 0; RRF k=0
- model classifier: `content-type-minilm@0.1.0` @ `bdaa846220e1` on cpu
- dataset: content-types v1.0.0 (synthetic)
- dataset_manifest_sha256: 6bc37f1bbc0b2089133e0cefb65c2e38ac590b63092deac06a16f57918e0340d
- base_model: sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41
- test: 470 synthetic examples from templates unseen in training
- ood: 44 Lumora workspace pages labelled by title rules
- tfidf_logreg: word 1-2 grams, min_df 2, C=1.0 (picked on validation)
- macro_f1: mean F1 over the labels present in the set

## Summary

| metric | value |
|---|---|
| test_majority_macro_f1 | 0.028 |
| test_majority_accuracy | 0.128 |
| test_tfidf_logreg_macro_f1 | 0.583 |
| test_tfidf_logreg_accuracy | 0.587 |
| test_transformer_macro_f1 | 0.968 |
| test_transformer_accuracy | 0.970 |
| ood_majority_macro_f1 | 0.021 |
| ood_majority_accuracy | 0.068 |
| ood_tfidf_logreg_macro_f1 | 0.537 |
| ood_tfidf_logreg_accuracy | 0.659 |
| ood_transformer_macro_f1 | 0.383 |
| ood_transformer_accuracy | 0.795 |
| test_transformer_ece | 0.018 |
| latency_single_p50_ms | 3.324 |
| latency_single_p95_ms | 3.608 |

## Details

### overall

|  | examples | accuracy | macro_f1 | ece | mean_confidence |
|---|---|---|---|---|---|
| test/majority | 470 | 0.128 | 0.028 | 0.000 | 0.128 |
| test/tfidf_logreg | 470 | 0.587 | 0.583 | 0.347 | 0.241 |
| test/transformer | 470 | 0.970 | 0.968 | 0.018 | 0.964 |
| ood/majority | 44 | 0.068 | 0.021 | 0.060 | 0.128 |
| ood/tfidf_logreg | 44 | 0.659 | 0.537 | 0.378 | 0.283 |
| ood/transformer | 44 | 0.795 | 0.383 | 0.181 | 0.968 |

### per_class_transformer_test

|  | precision | recall | f1 | support |
|---|---|---|---|---|
| decision | 1.000 | 0.933 | 0.966 | 60.000 |
| task_list | 0.857 | 1.000 | 0.923 | 60.000 |
| meeting_notes | 1.000 | 1.000 | 1.000 | 60.000 |
| status_update | 0.938 | 1.000 | 0.968 | 60.000 |
| idea | 1.000 | 0.800 | 0.889 | 50.000 |
| reference | 1.000 | 1.000 | 1.000 | 60.000 |
| question | 1.000 | 1.000 | 1.000 | 60.000 |
| profile | 1.000 | 1.000 | 1.000 | 60.000 |

### per_class_tfidf_logreg_test

|  | precision | recall | f1 | support |
|---|---|---|---|---|
| decision | 0.640 | 0.950 | 0.765 | 60.000 |
| task_list | 0.861 | 0.517 | 0.646 | 60.000 |
| meeting_notes | 0.348 | 0.517 | 0.416 | 60.000 |
| status_update | 0.658 | 0.417 | 0.510 | 60.000 |
| idea | 0.625 | 0.400 | 0.488 | 50.000 |
| reference | 0.860 | 0.717 | 0.782 | 60.000 |
| question | 1.000 | 0.333 | 0.500 | 60.000 |
| profile | 0.422 | 0.817 | 0.557 | 60.000 |

### per_class_transformer_ood

|  | precision | recall | f1 | support |
|---|---|---|---|---|
| decision | 0.333 | 0.667 | 0.444 | 3.000 |
| task_list | 0.500 | 0.500 | 0.500 | 2.000 |
| meeting_notes | 0.500 | 0.333 | 0.400 | 3.000 |
| status_update | 0.000 | 0.000 | 0.000 | 1.000 |
| reference | 0.969 | 0.939 | 0.954 | 33.000 |
| profile | 0.000 | 0.000 | 0.000 | 2.000 |

### confusion_transformer_test

|  | decision | task_list | meeting_notes | status_update | idea | reference | question | profile |
|---|---|---|---|---|---|---|---|---|
| decision | 56 | 0 | 0 | 4 | 0 | 0 | 0 | 0 |
| task_list | 0 | 60 | 0 | 0 | 0 | 0 | 0 | 0 |
| meeting_notes | 0 | 0 | 60 | 0 | 0 | 0 | 0 | 0 |
| status_update | 0 | 0 | 0 | 60 | 0 | 0 | 0 | 0 |
| idea | 0 | 10 | 0 | 0 | 40 | 0 | 0 | 0 |
| reference | 0 | 0 | 0 | 0 | 0 | 60 | 0 | 0 |
| question | 0 | 0 | 0 | 0 | 0 | 0 | 60 | 0 |
| profile | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 60 |

### confusion_tfidf_logreg_test

|  | decision | task_list | meeting_notes | status_update | idea | reference | question | profile |
|---|---|---|---|---|---|---|---|---|
| decision | 57 | 2 | 0 | 1 | 0 | 0 | 0 | 0 |
| task_list | 2 | 31 | 15 | 0 | 0 | 0 | 0 | 12 |
| meeting_notes | 0 | 0 | 31 | 0 | 0 | 0 | 0 | 29 |
| status_update | 0 | 0 | 32 | 25 | 0 | 2 | 0 | 1 |
| idea | 10 | 0 | 0 | 0 | 20 | 0 | 0 | 20 |
| reference | 0 | 0 | 0 | 12 | 0 | 43 | 0 | 5 |
| question | 20 | 3 | 0 | 0 | 12 | 5 | 20 | 0 |
| profile | 0 | 0 | 11 | 0 | 0 | 0 | 0 | 49 |

### confusion_transformer_ood

|  | decision | task_list | meeting_notes | status_update | idea | reference | question | profile |
|---|---|---|---|---|---|---|---|---|
| decision | 2 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| task_list | 0 | 1 | 0 | 0 | 0 | 1 | 0 | 0 |
| meeting_notes | 2 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| status_update | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| reference | 0 | 0 | 0 | 0 | 0 | 31 | 0 | 2 |
| profile | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |

### latency

```json
{
 "single_text_ms": {
  "count": 100,
  "mean_ms": 3.291,
  "p50_ms": 3.324,
  "p95_ms": 3.608,
  "max_ms": 4.082
 },
 "batched_texts_per_second": 810.3,
 "batched_texts": 470,
 "device": "cpu"
}
```

### tfidf_logreg_c_by_val_macro_f1

| key | value |
|---|---|
| 0.1 | 0.540 |
| 1.0 | 0.574 |
| 10.0 | 0.571 |
| 100.0 | 0.574 |

### set_sizes

| key | value |
|---|---|
| test | 470 |
| ood | 44 |

## Conclusions

- Test (unseen templates): transformer macro-F1 0.968 vs TF-IDF+LR 0.583 vs majority 0.028.
- OOD (workspace pages): transformer macro-F1 0.383, accuracy 0.795 vs TF-IDF+LR 0.537 / 0.659.
- Calibration: transformer ECE 0.018 on test, 0.181 on OOD.

## Limitations

- Training, validation and test data are synthetic templates written for this repository; real workspace pages are more varied.
- The OOD set is small (44 pages) and imbalanced (33 reference pages), labelled by title rules rather than by people; no question or idea pages exist in it.
- Labels are not mutually exclusive in reality (meeting notes contain decisions); the classifier predicts one dominant type per text.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
