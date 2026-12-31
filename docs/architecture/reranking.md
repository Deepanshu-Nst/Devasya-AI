# Reranking

Hybrid retrieval (see [hybrid-retrieval.md](hybrid-retrieval.md)) fuses lexical and vector
candidates with RRF, then a Cross-Encoder rescores the best fused candidates. All numbers below
come from `ml/evaluation/reports/` (dataset `workspace-eval` v1.0.0, 147 answerable queries,
synthetic; protocol in [ml-evaluation.md](ml-evaluation.md)).

## Model and settings

| Item                     | Value                                                                                      |
| ------------------------ | ------------------------------------------------------------------------------------------ |
| Model                    | `cross-encoder/ms-marco-MiniLM-L-6-v2` (22.7M parameters, MS MARCO passage ranking)        |
| Pinned revision          | `233902d25c440f23af6f7d6e94d2946bac0bee0a`                                                 |
| Input                    | `"{page_title}\n{heading_context}\n{text}"`, at most 2000 characters, model max length 512 |
| Candidates               | top `RETRIEVAL_RERANK_CANDIDATES` = 30 fused candidates                                    |
| Output                   | one unbounded logit per pair; order by (score desc, RRF desc, block id)                    |
| Device in the evaluation | CPU, batch size 16                                                                         |

## Measured effect (hybrid vs hybrid + rerank)

Final run `reranker-20261218T190313Z` (after the lexical OR-query change; an earlier run with
AND-semantics lexical queries gave hybrid 0.790 → 0.862).

| Metric    | hybrid | hybrid + rerank | change (95% bootstrap CI) |
| --------- | ------ | --------------- | ------------------------- |
| nDCG@10   | 0.764  | 0.869           | +0.105 (+0.069 to +0.141) |
| MRR@10    | 0.764  | 0.881           | +0.116 (+0.072 to +0.163) |
| Recall@5  | 0.827  | 0.914           |                           |
| Recall@10 | 0.905  | 0.960           | +0.056 (+0.024 to +0.091) |

The gain is largest on paraphrase (0.600 → 0.815), historical (0.663 → 0.834),
injection-probe, multi-page and nested queries; entity and keyword queries barely change
(entity 0.904 → 0.897).

Latency (Apple M3, CPU, 416 blocks, one query at a time): hybrid p50 21 ms / p95 25 ms;
hybrid + rerank p50 69 ms / p95 87 ms, so reranking 30 candidates adds about 45 ms. The
benchmark measured the rerank stage at 42–44 ms p50 at 100, 1,000 and 10,000 blocks.

## Other rerankers

`BAAI/bge-reranker-base` (revision `2cfc18c9415c912f9d8155881c133215df768a70`) gives nDCG@10
0.843, below MiniLM-L6 (0.869), at about 5x the latency (p50 355 ms). It is not used.

## Fine-tuning status

Fine-tuning **ran**. Pipeline: `ml/src/devasya_ml/training/reranker.py`, config
`ml/training/reranker.config.json`, `make reranker-train`.

- Data: the TRAIN split (13 pages, 82 blocks, 59 queries; no page, query or block text shared with
  the eval split, checked at start). 43 queries fit the model, 10 are held out for validation.
- Examples: 255 (positives, 3 TF-IDF hard negatives per positive, 1 random negative), binary
  cross-entropy, 2 epochs, learning rate 1e-5, batch 16, seed 1234, CPU. Training took 12 s.
- Artifact: `ml/artifacts/reranking/0.1.0/` (git-ignored) with `artifact.json` (`ModelArtifact`).
- Held-out TRAIN queries: MRR@10 0.845 and nDCG@10 0.882 before and after (no change; 10 queries).
- Eval split, never used for training (final run `reranker-20261218T190313Z`): nDCG@10 0.882 vs
  0.869 for the base reranker (+0.013), MRR@10 0.901 vs 0.881, Recall@10 0.963 vs 0.960. The
  first run measured +0.011 (95% CI +0.003 to +0.020).

The measured improvement is small. It is statistically distinguishable from zero on this set but
tiny in absolute terms, comes from a very small training set written by the same authors as the
eval set, and was not checked on any independent data. The API keeps the pinned base model. A
fine-tuned artifact should only be adopted after evaluation on real, non-synthetic workspace data.
