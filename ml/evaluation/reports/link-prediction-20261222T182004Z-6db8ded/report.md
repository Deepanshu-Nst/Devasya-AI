# Link prediction on lumora-eval.json: heuristics vs GraphSAGE

- run id: `link-prediction-20261222T182004Z-6db8ded`  kind: `link_prediction`  created: 2026-12-22 18:20 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 20; candidates: lexical 0, semantic 0, rerank 0; RRF k=0
- graph: lumora-eval.json
- graph_sha256: 93b6cbbca5e24f775a73f148f2cc7d0ef5d584daca3e857f1266d8b71441d86d
- split: spanning forest kept in train; val 0.1, test 0.2 of usable edges; held-out edges removed from message passing; one sampled non-edge per positive for AUC/AP
- ranking: each test edge vs up to 100 corrupted tails
- graphsage: node-type one-hot + log degree + learnable 32-d node embedding; 2 x SAGE(mean), hidden 64, Hadamard MLP decoder, BCE; early stopping on val AUC (min 100 epochs, patience 100)
- seeds: 1234, 1, 2, 3, 4
- artifact: artifacts/link_prediction/0.1.0

## Summary

| metric | value |
|---|---|
| nodes | 142.000 |
| usable_edges | 194.000 |
| graphsage_test_auc | 0.882 |
| graphsage_test_auc_mean_over_seeds | 0.903 |
| best_heuristic | preferential_attachment |
| best_heuristic_test_auc | 0.808 |
| graphsage_seconds_all_seeds | 1.700 |

## Details

### methods

|  | val_auc | val_ap | test_auc | test_ap | test_hits@10 | test_hits@20 | test_mrr |
|---|---|---|---|---|---|---|---|
| common_neighbours | 0.773 | 0.685 | 0.706 | 0.628 | 0.436 | 0.436 | 0.254 |
| jaccard | 0.776 | 0.711 | 0.711 | 0.671 | 0.436 | 0.436 | 0.267 |
| adamic_adar | 0.773 | 0.685 | 0.702 | 0.628 | 0.436 | 0.436 | 0.316 |
| preferential_attachment | 0.770 | 0.690 | 0.808 | 0.764 | 0.308 | 0.513 | 0.107 |
| graphsage | 0.922 | 0.926 | 0.882 | 0.877 | 0.487 | 0.692 | 0.146 |

### graphsage_per_seed

|  | val_auc | val_ap | test_auc | test_ap | test_hits@10 | test_hits@20 | test_mrr | best_epoch | epochs_run | seconds |
|---|---|---|---|---|---|---|---|---|---|---|
| 1234 | 0.922 | 0.926 | 0.882 | 0.877 | 0.487 | 0.692 | 0.146 | 113.000 | 213.000 | 0.943 |
| 1 | 0.970 | 0.977 | 0.921 | 0.939 | 0.462 | 0.744 | 0.212 | 128.000 | 228.000 | 0.200 |
| 2 | 0.862 | 0.769 | 0.903 | 0.906 | 0.538 | 0.821 | 0.204 | 109.000 | 209.000 | 0.185 |
| 3 | 0.928 | 0.917 | 0.924 | 0.913 | 0.513 | 0.641 | 0.296 | 152.000 | 252.000 | 0.220 |
| 4 | 0.936 | 0.941 | 0.882 | 0.882 | 0.410 | 0.564 | 0.175 | 105.000 | 205.000 | 0.179 |

### graphsage_mean_stdev

|  | mean | stdev |
|---|---|---|
| val_auc | 0.923 | 0.035 |
| val_ap | 0.906 | 0.072 |
| test_auc | 0.903 | 0.018 |
| test_ap | 0.903 | 0.022 |
| test_hits@10 | 0.482 | 0.044 |
| test_hits@20 | 0.692 | 0.087 |
| test_mrr | 0.207 | 0.050 |

### split

| key | value |
|---|---|
| train_edges | 136 |
| val_edges | 19 |
| test_edges | 39 |
| val_negatives | 19 |
| test_negatives | 39 |

### graph

```json
{
 "nodes": 142,
 "usable_edges": 194,
 "isolated_nodes": 3,
 "mean_degree": 2.732,
 "max_degree": 11,
 "nodes_by_type": {
  "custom": 2,
  "decision": 12,
  "event": 5,
  "organization": 7,
  "page": 45,
  "person": 9,
  "project": 1,
  "task": 12,
  "tool": 14,
  "topic": 35
 },
 "edges_by_type": {
  "ASSIGNED_TO": 3,
  "BELONGS_TO": 8,
  "DECIDED_IN": 10,
  "MENTIONS": 140,
  "OWNS": 4,
  "PARTICIPATED_IN": 10,
  "RELATED_TO": 13,
  "SUPERSEDES": 6
 },
 "dropped_edges": {
  "status": 0,
  "self_loop": 0,
  "duplicate": 5,
  "dangling": 0
 }
}
```

## Conclusions

- GraphSAGE test ROC-AUC 0.882 (mean over 5 seeds 0.903 +- 0.018) vs best heuristic preferential_attachment 0.808: GraphSAGE beats the best heuristic on this graph.

## Limitations

- 39 test edges; metric differences of a few points are within split noise.
- Edges include inferred (extracted) relations; the model learns the extractor's patterns as well as the workspace structure.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
