# Knowledge-graph extraction vs gold annotations (heuristic-v1)

- run id: `graph-extraction-20261222T181237Z-6db8ded`  kind: `graph_extraction`  created: 2026-12-22 18:12 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `graph-gold` v1.0.0 (eval, synthetic), 16 queries, 16 pages, 143 blocks, sha256 `3c33b0834af70085...`
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model reranker: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44` on cpu
- entity_matching: same type; normalized name, or word Dice >= 0.5 for decision/task/event
- unscored: relations MENTIONS, RELATED_TO; entity types page, topic, concept
- database: devasya_tmp_graph_eval
- extractor: heuristic-v1
- graph_max_depth: 2
- graph_max_nodes: 60
- graph_auto_merge_threshold: 0.92
- graph_candidate_threshold: 0.75
- graph_build: {"pages": 45, "merged": 0, "archived_pages": 0, "failed_page_updates": 0, "nodes": 142, "edges": 199, "seconds": 1.64}
- model_load_seconds: embedding:bge-small=4.4, reranker:minilm-l6=0.0

## Summary

| metric | value |
|---|---|
| entity_precision | 0.987 |
| entity_recall | 0.904 |
| entity_f1 | 0.943 |
| relation_precision | 0.829 |
| relation_recall | 0.756 |
| relation_f1 | 0.791 |
| person_recall_max_group_gap | 0.000 |
| extractor | heuristic-v1 |

## Details

### entities

```json
{
 "overall": {
  "precision": 0.9868,
  "recall": 0.9036,
  "f1": 0.9434,
  "tp": 75,
  "fp": 1,
  "fn": 8
 },
 "by_type": {
  "decision": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 12,
   "fp": 0,
   "fn": 0
  },
  "event": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 8,
   "fp": 0,
   "fn": 0
  },
  "organization": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 10,
   "fp": 0,
   "fn": 0
  },
  "person": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 20,
   "fp": 0,
   "fn": 0
  },
  "product": {
   "precision": 1.0,
   "recall": 0.1111,
   "f1": 0.2,
   "tp": 1,
   "fp": 0,
   "fn": 8
  },
  "project": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 3,
   "fp": 0,
   "fn": 0
  },
  "task": {
   "precision": 0.8889,
   "recall": 1.0,
   "f1": 0.9412,
   "tp": 8,
   "fp": 1,
   "fn": 0
  },
  "tool": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 13,
   "fp": 0,
   "fn": 0
  }
 }
}
```

### relations

```json
{
 "overall": {
  "precision": 0.8293,
  "recall": 0.7556,
  "f1": 0.7907,
  "tp": 34,
  "fp": 7,
  "fn": 11
 },
 "by_type": {
  "ASSIGNED_TO": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 3,
   "fp": 0,
   "fn": 0
  },
  "BELONGS_TO": {
   "precision": 0.25,
   "recall": 0.3333,
   "f1": 0.2857,
   "tp": 2,
   "fp": 6,
   "fn": 4
  },
  "CREATED": {
   "precision": 0.0,
   "recall": 0.0,
   "f1": 0.0,
   "tp": 0,
   "fp": 0,
   "fn": 1
  },
  "DECIDED_IN": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 12,
   "fp": 0,
   "fn": 0
  },
  "DEPENDS_ON": {
   "precision": 0.0,
   "recall": 0.0,
   "f1": 0.0,
   "tp": 0,
   "fp": 0,
   "fn": 5
  },
  "OWNS": {
   "precision": 1.0,
   "recall": 0.8,
   "f1": 0.8889,
   "tp": 4,
   "fp": 0,
   "fn": 1
  },
  "PARTICIPATED_IN": {
   "precision": 0.9,
   "recall": 1.0,
   "f1": 0.9474,
   "tp": 9,
   "fp": 1,
   "fn": 0
  },
  "SUPERSEDES": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 4,
   "fp": 0,
   "fn": 0
  }
 }
}
```

### per_page

```json
[
 {
  "page": "handbook-welcome",
  "entities": {
   "precision": 1.0,
   "recall": 0.8333,
   "f1": 0.9091,
   "tp": 5,
   "fp": 0,
   "fn": 1
  },
  "relations": {
   "precision": 0.0,
   "recall": 0.0,
   "f1": 0.0,
   "tp": 0,
   "fp": 0,
   "fn": 5
  }
 },
 {
  "page": "meeting-2025-02-18-vendors",
  "entities": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 9,
   "fp": 0,
   "fn": 0
  },
  "relations": {
   "precision": 0.875,
   "recall": 1.0,
   "f1": 0.9333,
   "tp": 7,
   "fp": 1,
   "fn": 0
  }
 },
 {
  "page": "meeting-2025-05-12-product-sync",
  "entities": {
   "precision": 0.9091,
   "recall": 1.0,
   "f1": 0.9524,
   "tp": 10,
   "fp": 1,
   "fn": 0
  },
  "relations": {
   "precision": 0.7,
   "recall": 1.0,
   "f1": 0.8235,
   "tp": 7,
   "fp": 3,
   "fn": 0
  }
 },
 {
  "page": "meeting-2025-06-03-security-review",
  "entities": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 5,
   "fp": 0,
   "fn": 0
  },
  "relations": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 4,
   "fp": 0,
   "fn": 0
  }
 },
 {
  "page": "decision-log-2025",
  "entities": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 9,
   "fp": 0,
   "fn": 0
  },
  "relations": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 4,
   "fp": 0,
   "fn": 0
  }
 },
 {
  "page": "supplier-voltcore",
  "entities": {
   "precision": 1.0,
   "recall": 0.5,
   "f1": 0.6667,
   "tp": 1,
   "fp": 0,
   "fn": 1
  },
  "relations": {
   "precision": 0.0,
   "recall": 0.0,
   "f1": 0.0,
   "tp": 0,
   "fp": 0,
   "fn": 0
  }
 },
 {
  "page": "customer-harborline",
  "entities": {
   "precision": 1.0,
   "recall": 0.75,
   "f1": 0.8571,
   "tp": 3,
   "fp": 0,
   "fn": 1
  },
  "relations": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 1,
   "fp": 0,
   "fn": 0
  }
 },
 {
  "page": "customer-brightmart",
  "entities": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 3,
   "fp": 0,
   "fn": 0
  },
  "relations": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 1,
   "fp": 0,
   "fn": 0
  }
 },
 {
  "page": "prd-obstacle-avoidance-v2",
  "entities": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 2,
   "fp": 0,
   "fn": 0
  },
  "relations": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 1,
   "fp": 0,
   "fn": 0
  }
 },
 {
  "page": "tech-debt-register",
  "entities": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 7,
   "fp": 0,
   "fn": 0
  },
  "relations": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 3,
   "fp": 0,
   "fn": 0
  }
 },
 {
  "page": "incident-2025-03-stall",
  "entities": {
   "precision": 1.0,
   "recall": 0.8333,
   "f1": 0.9091,
   "tp": 5,
   "fp": 0,
   "fn": 1
  },
  "relations": {
   "precision": 0.3333,
   "recall": 1.0,
   "f1": 0.5,
   "tp": 1,
   "fp": 2,
   "fn": 0
  }
 },
 {
  "page": "incident-2024-11-docks",
  "entities": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 2,
   "fp": 0,
   "fn": 0
  },
  "relations": {
   "precision": 0.0,
   "recall": 0.0,
   "f1": 0.0,
   "tp": 0,
   "fp": 1,
   "fn": 1
  }
 },
 {
  "page": "adr-014-nats-jetstream",
  "entities": {
   "precision": 1.0,
   "recall": 0.8,
   "f1": 0.8889,
   "tp": 4,
   "fp": 0,
   "fn": 1
  },
  "relations": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 3,
   "fp": 0,
   "fn": 0
  }
 },
 {
  "page": "adr-001-message-broker",
  "entities": {
   "precision": 1.0,
   "recall": 0.6667,
   "f1": 0.8,
   "tp": 2,
   "fp": 0,
   "fn": 1
  },
  "relations": {
   "precision": 1.0,
   "recall": 1.0,
   "f1": 1.0,
   "tp": 2,
   "fp": 0,
   "fn": 0
  }
 },
 {
  "page": "competitor-analysis",
  "entities": {
   "precision": 1.0,
   "recall": 0.6667,
   "f1": 0.8,
   "tp": 2,
   "fp": 0,
   "fn": 1
  },
  "relations": {
   "precision": 0.0,
   "recall": 0.0,
   "f1": 0.0,
   "tp": 0,
   "fp": 0,
   "fn": 0
  }
 },
 {
  "page": "beacon-architecture",
  "entities": {
   "precision": 1.0,
   "recall": 0.8571,
   "f1": 0.9231,
   "tp": 6,
   "fp": 0,
   "fn": 1
  },
  "relations": {
   "precision": 0.0,
   "recall": 0.0,
   "f1": 0.0,
   "tp": 0,
   "fp": 0,
   "fn": 5
  }
 }
]
```

### fairness_person_recall

```json
{
 "method": "devasya_ml.fairness counterfactual_texts: the person names of the annotated pages are replaced by synthetic names of each group (everything else identical), the deterministic extractor runs on every version; recall of the substituted names.",
 "per_group": {
  "original": {
   "person_recall": 1.0
  },
  "anglo": {
   "person_recall": 1.0
  },
  "hispanic": {
   "person_recall": 1.0
  },
  "south_asian": {
   "person_recall": 1.0
  },
  "east_asian": {
   "person_recall": 1.0
  },
  "west_african": {
   "person_recall": 1.0
  },
  "arabic": {
   "person_recall": 1.0
  }
 },
 "counts": {
  "original": {
   "found": 20,
   "total": 20
  },
  "anglo": {
   "found": 20,
   "total": 20
  },
  "hispanic": {
   "found": 20,
   "total": 20
  },
  "south_asian": {
   "found": 20,
   "total": 20
  },
  "east_asian": {
   "found": 20,
   "total": 20
  },
  "west_african": {
   "found": 20,
   "total": 20
  },
  "arabic": {
   "found": 20,
   "total": 20
  }
 },
 "max_gap": {
  "person_recall": 0.0
 },
 "original_recall": 1.0
}
```

### heldout_train_split

```json
{
 "pages": 13,
 "predicted_entities_by_type": {
  "task": 3,
  "topic": 18
 }
}
```

### graph_build

| key | value |
|---|---|
| pages | 45 |
| merged | 0 |
| archived_pages | 0 |
| failed_page_updates | 0 |
| nodes | 142 |
| edges | 199 |
| seconds | 1.640 |

## Conclusions

- Entities: P 0.987 R 0.904 F1 0.943; relations: P 0.829 R 0.756 F1 0.791 (micro, 16 pages).
- Person recall per name-origin group: original 1.00, anglo 1.00, hispanic 1.00, south_asian 1.00, east_asian 1.00, west_african 1.00, arabic 1.00; max gap 0.0.

## Limitations

- In-sample: the heuristic-v1 patterns were written while reading these eval pages, so the extraction scores are not a held-out estimate. A held-out sanity check on the 13 train-split pages (no gold) is in details.heldout_train_split.
- Synthetic, small data: 16 annotated pages and 34 questions over one fictional company. Differences of a few points are within noise (see the bootstrap intervals).
- The gold annotations and questions were written by the same team that wrote the extractor, from the pages; absolute numbers are optimistic for real workspaces.
- The extractor is a deterministic pattern extractor (heuristic-v1); the optional LLM relation extraction was not evaluated (no external LLM calls in this run).
- Retrieval level only: whether an answer generated from the fused evidence is better was not measured here.
- The worker role cannot read pages.parent_page_id or blocks.properties on this schema, so structural parent/link edges were not exercised (the eval corpus is flat anyway).

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
