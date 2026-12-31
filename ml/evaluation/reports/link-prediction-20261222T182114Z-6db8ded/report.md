# Link prediction on lumora-eval.json: heuristics vs GraphSAGE

- run id: `link-prediction-20261222T182114Z-6db8ded`  kind: `link_prediction`  created: 2026-12-22 18:21 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 20; candidates: lexical 0, semantic 0, rerank 0; RRF k=0
- graph: lumora-eval.json
- graph_sha256: f5290ed0c21f93824e60e558993945d8a1069a4369bfbb7f7582c2ce9d586864
- split: spanning forest kept in train; val 0.1, test 0.2 of usable edges; held-out edges removed from message passing; one sampled non-edge per positive for AUC/AP
- ranking: each test edge vs up to 100 corrupted tails
- graphsage: node-type one-hot + log degree + learnable 32-d node embedding; 2 x SAGE(mean), hidden 64, Hadamard MLP decoder, BCE; early stopping on val AUC (min 100 epochs, patience 100)
- seeds: 1234, 1, 2, 3, 4
- artifact: skipped: 0.1.0 exists

## Summary

| metric | value |
|---|---|
| nodes | 141.000 |
| usable_edges | 192.000 |
| graphsage_test_auc | 0.891 |
| graphsage_test_auc_mean_over_seeds | 0.886 |
| best_heuristic | preferential_attachment |
| best_heuristic_test_auc | 0.739 |
| graphsage_seconds_all_seeds | 1.900 |

## Details

### methods

|  | val_auc | val_ap | test_auc | test_ap | test_hits@10 | test_hits@20 | test_mrr |
|---|---|---|---|---|---|---|---|
| common_neighbours | 0.763 | 0.734 | 0.724 | 0.619 | 0.500 | 0.500 | 0.304 |
| jaccard | 0.763 | 0.734 | 0.724 | 0.645 | 0.500 | 0.500 | 0.338 |
| adamic_adar | 0.763 | 0.734 | 0.724 | 0.661 | 0.500 | 0.500 | 0.311 |
| preferential_attachment | 0.673 | 0.658 | 0.739 | 0.709 | 0.184 | 0.368 | 0.055 |
| graphsage | 0.945 | 0.939 | 0.891 | 0.896 | 0.421 | 0.553 | 0.166 |

### graphsage_per_seed

|  | val_auc | val_ap | test_auc | test_ap | test_hits@10 | test_hits@20 | test_mrr | best_epoch | epochs_run | seconds |
|---|---|---|---|---|---|---|---|---|---|---|
| 1234 | 0.945 | 0.939 | 0.891 | 0.896 | 0.421 | 0.553 | 0.166 | 195.000 | 295.000 | 0.953 |
| 1 | 0.920 | 0.925 | 0.894 | 0.887 | 0.447 | 0.632 | 0.215 | 111.000 | 211.000 | 0.189 |
| 2 | 0.906 | 0.913 | 0.851 | 0.847 | 0.421 | 0.579 | 0.285 | 120.000 | 220.000 | 0.194 |
| 3 | 0.950 | 0.961 | 0.913 | 0.892 | 0.421 | 0.711 | 0.190 | 163.000 | 263.000 | 0.236 |
| 4 | 0.903 | 0.880 | 0.883 | 0.906 | 0.447 | 0.605 | 0.260 | 271.000 | 371.000 | 0.326 |

### graphsage_mean_stdev

|  | mean | stdev |
|---|---|---|
| val_auc | 0.925 | 0.019 |
| val_ap | 0.924 | 0.027 |
| test_auc | 0.886 | 0.020 |
| test_ap | 0.886 | 0.020 |
| test_hits@10 | 0.432 | 0.013 |
| test_hits@20 | 0.616 | 0.054 |
| test_mrr | 0.223 | 0.044 |

### split

| key | value |
|---|---|
| train_edges | 135 |
| val_edges | 19 |
| test_edges | 38 |
| val_negatives | 19 |
| test_negatives | 38 |

### graph

```json
{
 "nodes": 141,
 "usable_edges": 192,
 "isolated_nodes": 3,
 "mean_degree": 2.723,
 "max_degree": 10,
 "nodes_by_type": {
  "custom": 2,
  "decision": 12,
  "event": 5,
  "organization": 7,
  "page": 45,
  "person": 9,
  "project": 1,
  "task": 11,
  "tool": 14,
  "topic": 35
 },
 "edges_by_type": {
  "ASSIGNED_TO": 3,
  "BELONGS_TO": 7,
  "DECIDED_IN": 11,
  "MENTIONS": 138,
  "OWNS": 2,
  "PARTICIPATED_IN": 10,
  "RELATED_TO": 15,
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

- GraphSAGE test ROC-AUC 0.891 (mean over 5 seeds 0.886 +- 0.020) vs best heuristic preferential_attachment 0.739: GraphSAGE beats the best heuristic on this graph.

## Limitations

- 38 test edges; metric differences of a few points are within split noise.
- Edges include inferred (extracted) relations; the model learns the extractor's patterns as well as the workspace structure.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
