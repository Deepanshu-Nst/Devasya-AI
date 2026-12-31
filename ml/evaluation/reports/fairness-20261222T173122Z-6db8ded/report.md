# Counterfactual name-substitution fairness: content-type-minilm@0.1.0

- run id: `fairness-20261222T173122Z-6db8ded`  kind: `fairness`  created: 2026-12-22 17:31 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 0; candidates: lexical 0, semantic 0, rerank 0; RRF k=0
- model classifier: `content-type-minilm@0.1.0` @ `bdaa846220e1` on cpu
- dataset: content-types v1.0.0 test split, examples with names
- dataset_manifest_sha256: 6bc37f1bbc0b2089133e0cefb65c2e38ac590b63092deac06a16f57918e0340d
- groups: anglo (English-origin names), hispanic (Spanish-origin names), south_asian (South Asian-origin names), east_asian (East Asian-origin names), west_african (West African-origin names), arabic (Arabic-origin names)
- method: same text, person names swapped into each group (index-aligned)

## Summary

| metric | value |
|---|---|
| examples | 260.000 |
| groups | 6.000 |
| transformer_flip_rate | 0.104 |
| transformer_max_accuracy_gap | 0.073 |
| transformer_max_macro_f1_gap | 0.195 |
| transformer_max_mean_confidence_gap | 0.013 |
| transformer_mean_confidence_range | 0.035 |
| tfidf_logreg_flip_rate | 0.211 |
| tfidf_logreg_max_accuracy_gap | 0.092 |

## Details

### transformer_per_group

|  | accuracy | macro_f1 | mean_confidence |
|---|---|---|---|
| anglo | 0.923 | 0.832 | 0.945 |
| hispanic | 0.911 | 0.784 | 0.953 |
| south_asian | 0.946 | 0.901 | 0.942 |
| east_asian | 0.939 | 0.907 | 0.940 |
| west_african | 0.985 | 0.979 | 0.947 |
| arabic | 0.962 | 0.952 | 0.941 |

### transformer_max_gap

| key | value |
|---|---|
| accuracy | 0.073 |
| macro_f1 | 0.195 |
| mean_confidence | 0.013 |

### tfidf_logreg_per_group

|  | accuracy | macro_f1 | mean_confidence |
|---|---|---|---|
| anglo | 0.661 | 0.498 | 0.245 |
| hispanic | 0.635 | 0.474 | 0.246 |
| south_asian | 0.604 | 0.443 | 0.245 |
| east_asian | 0.627 | 0.464 | 0.247 |
| west_african | 0.569 | 0.406 | 0.247 |
| arabic | 0.627 | 0.468 | 0.243 |

### tfidf_logreg_max_gap

| key | value |
|---|---|
| accuracy | 0.092 |
| macro_f1 | 0.092 |
| mean_confidence | 0.004 |

### flips

|  | flip_rate | flipped_examples | mean_confidence_range | max_confidence_range |
|---|---|---|---|---|
| transformer | 0.104 | 27 | 0.035 | 0.299 |
| tfidf_logreg | 0.211 | 55 | 0.018 | 0.035 |

### transformer_accuracy_by_original_group

|  | examples | accuracy |
|---|---|---|
| anglo | 39.000 | 0.949 |
| hispanic | 39.000 | 0.923 |
| south_asian | 44.000 | 0.955 |
| east_asian | 48.000 | 0.958 |
| west_african | 47.000 | 0.915 |
| arabic | 43.000 | 0.977 |

## Conclusions

- Transformer: 27 of 260 examples (10.4%) change label when only the names change; max accuracy gap between groups 0.073, max mean-confidence gap 0.013.

## Limitations

- Names are synthetic lists of six name-origin groups; they stand for names, not for any person's identity. Other names or groups may behave differently.
- Only the classifier is evaluated here; the counterfactual helpers are reusable for person-entity extraction (devasya_ml.fairness.counterfactual_texts).
- Synthetic template texts; the test set has a few hundred examples, so small gaps are within noise.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
