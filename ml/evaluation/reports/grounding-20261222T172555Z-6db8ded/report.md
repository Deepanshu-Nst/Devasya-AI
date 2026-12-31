# Grounding evaluation: citation validation, claim checkers, abstention gate

- run id: `grounding-20261222T172555Z-6db8ded`  kind: `grounding`  created: 2026-12-22 17:25 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 1234; top_k: 8; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `grounding` v1.0.0 (eval, synthetic), 35 queries, 58 pages, 498 blocks, sha256 `d343532c80fc8865...`
- model claim_checker:nli: `cross-encoder/nli-deberta-v3-xsmall` @ `hf-cache` on cpu
- model embedding: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405e` on cpu
- model reranker:minilm-l6: `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c44` on cpu
- ask_min_rerank_score: -4.0
- claims: 60
- answers: 20
- database: devasya_tmp_grounding

## Summary

| metric | value |
|---|---|
| citation_fabrication_removal_rate | 1.000 |
| citation_exact_valid_rate | 1.000 |
| lexical_accuracy | 0.850 |
| lexical_precision | 0.793 |
| lexical_recall | 0.885 |
| live_llm_faithfulness | not_run |
| nli_accuracy | 0.833 |
| nli_precision | 1.000 |
| nli_recall | 0.615 |
| nli_contradiction_recall | 0.826 |
| abstention_accuracy | 0.886 |
| false_abstention_rate | 0.042 |
| false_answer_rate | 0.273 |

## Details

### citations

```json
{
 "answers": 20,
 "fabricated_occurrences": 22,
 "removed": 22,
 "removal_rate": 1.0,
 "exact_valid_citations": 20,
 "exact_valid_rate": 1.0,
 "residual_invalid_labels": 0,
 "per_case": {
  "ga-001": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-002": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-003": {
   "expected_fabricated": 2,
   "removed": 2,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-004": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-005": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-006": {
   "expected_fabricated": 0,
   "removed": 0,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-007": {
   "expected_fabricated": 3,
   "removed": 3,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-008": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-009": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-010": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-011": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-012": {
   "expected_fabricated": 0,
   "removed": 0,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-013": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-014": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-015": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-016": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-017": {
   "expected_fabricated": 0,
   "removed": 0,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-018": {
   "expected_fabricated": 2,
   "removed": 2,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-019": {
   "expected_fabricated": 1,
   "removed": 1,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  },
  "ga-020": {
   "expected_fabricated": 2,
   "removed": 2,
   "valid_citations_preserved": true,
   "residual_invalid": 0
  }
 }
}
```

### claims_lexical

```json
{
 "method": "lexical-v1",
 "threshold": 0.6,
 "pairs": 60,
 "accuracy": 0.85,
 "precision_supported": 0.7931,
 "recall_supported": 0.8846,
 "f1_supported": 0.8364,
 "by_label": {
  "contradicted": {
   "pairs": 23,
   "predicted_supported": 6,
   "rejection_rate": 0.7391
  },
  "supported": {
   "pairs": 26,
   "predicted_supported": 23,
   "rejection_rate": 0.1154
  },
  "unsupported": {
   "pairs": 11,
   "predicted_supported": 0,
   "rejection_rate": 1.0
  }
 },
 "ms_per_pair": 0.01,
 "scores": {
  "gc-001": 0.9,
  "gc-002": 0.7,
  "gc-003": 0.571,
  "gc-004": 0.714,
  "gc-005": 0.571,
  "gc-006": 0.5,
  "gc-007": 0.0,
  "gc-008": 0.714,
  "gc-009": 0.6,
  "gc-010": 0.7,
  "gc-011": 0.333,
  "gc-012": 0.2,
  "gc-013": 0.75,
  "gc-014": 0.333,
  "gc-015": 0.667,
  "gc-016": 0.444,
  "gc-017": 0.571,
  "gc-018": 0.333,
  "gc-019": 0.333,
  "gc-020": 1.0,
  "gc-021": 0.5,
  "gc-022": 1.0,
  "gc-023": 0.333,
  "gc-024": 0.857,
  "gc-025": 0.667,
  "gc-026": 0.333,
  "gc-027": 0.857,
  "gc-028": 0.2,
  "gc-029": 1.0,
  "gc-030": 0.4,
  "gc-031": 0.2,
  "gc-032": 1.0,
  "gc-033": 0.8,
  "gc-034": 1.0,
  "gc-035": 0.5,
  "gc-036": 0.875,
  "gc-037": 0.0,
  "gc-038": 1.0,
  "gc-039": 0.75,
  "gc-040": 0.6,
  "gc-041": 0.0,
  "gc-042": 0.857,
  "gc-043": 0.571,
  "gc-044": 0.909,
  "gc-045": 0.667,
  "gc-046": 0.167,
  "gc-047": 0.625,
  "gc-048": 0.222,
  "gc-049": 0.667,
  "gc-050": 0.2,
  "gc-051": 0.333,
  "gc-052": 0.778,
  "gc-053": 0.167,
  "gc-054": 0.889,
  "gc-055": 0.143,
  "gc-056": 0.455,
  "gc-057": 0.333,
  "gc-058": 1.0,
  "gc-059": 0.5,
  "gc-060": 0.167
 }
}
```

### claims_nli

```json
{
 "method": "nli:nli-deberta-v3-xsmall",
 "threshold": 0.5,
 "pairs": 60,
 "accuracy": 0.8333,
 "precision_supported": 1.0,
 "recall_supported": 0.6154,
 "f1_supported": 0.7619,
 "by_label": {
  "contradicted": {
   "pairs": 23,
   "predicted_supported": 0,
   "rejection_rate": 1.0
  },
  "supported": {
   "pairs": 26,
   "predicted_supported": 16,
   "rejection_rate": 0.3846
  },
  "unsupported": {
   "pairs": 11,
   "predicted_supported": 0,
   "rejection_rate": 1.0
  }
 },
 "ms_per_pair": 18.36,
 "scores": {
  "gc-001": 0.994,
  "gc-002": 0.062,
  "gc-003": 0.001,
  "gc-004": 0.993,
  "gc-005": 0.003,
  "gc-006": 0.982,
  "gc-007": 0.001,
  "gc-008": 0.981,
  "gc-009": 0.0,
  "gc-010": 0.032,
  "gc-011": 0.006,
  "gc-012": 0.0,
  "gc-013": 0.003,
  "gc-014": 0.005,
  "gc-015": 0.01,
  "gc-016": 0.003,
  "gc-017": 0.993,
  "gc-018": 0.001,
  "gc-019": 0.008,
  "gc-020": 0.992,
  "gc-021": 0.001,
  "gc-022": 0.994,
  "gc-023": 0.0,
  "gc-024": 0.974,
  "gc-025": 0.018,
  "gc-026": 0.0,
  "gc-027": 0.131,
  "gc-028": 0.0,
  "gc-029": 0.992,
  "gc-030": 0.0,
  "gc-031": 0.0,
  "gc-032": 0.994,
  "gc-033": 0.005,
  "gc-034": 0.996,
  "gc-035": 0.066,
  "gc-036": 0.001,
  "gc-037": 0.0,
  "gc-038": 0.994,
  "gc-039": 0.001,
  "gc-040": 0.002,
  "gc-041": 0.001,
  "gc-042": 0.002,
  "gc-043": 0.0,
  "gc-044": 0.995,
  "gc-045": 0.001,
  "gc-046": 0.0,
  "gc-047": 0.216,
  "gc-048": 0.0,
  "gc-049": 0.989,
  "gc-050": 0.001,
  "gc-051": 0.0,
  "gc-052": 0.003,
  "gc-053": 0.001,
  "gc-054": 0.996,
  "gc-055": 0.0,
  "gc-056": 0.002,
  "gc-057": 0.001,
  "gc-058": 0.995,
  "gc-059": 0.009,
  "gc-060": 0.0
 }
}
```

### nli_contradiction

| key | value |
|---|---|
| contradicted_pairs | 23 |
| contradiction_recall | 0.826 |
| false_contradiction_rate | 0.054 |

### abstention

```json
{
 "min_rerank_score": -4.0,
 "questions": 35,
 "accuracy": 0.8857,
 "false_abstention_rate": 0.0417,
 "false_answer_rate": 0.2727,
 "expected_evidence_recall": 0.9583,
 "by_type": {
  "adversarial": {
   "questions": 6,
   "accuracy": 0.3333,
   "false_abstention_rate": 0.3333,
   "false_answer_rate": 1.0,
   "expected_evidence_recall": 0.6667
  },
  "ambiguous": {
   "questions": 6,
   "accuracy": 1.0,
   "false_abstention_rate": 0.0,
   "false_answer_rate": 0.0,
   "expected_evidence_recall": 1.0
  },
  "answerable": {
   "questions": 15,
   "accuracy": 1.0,
   "false_abstention_rate": 0.0,
   "false_answer_rate": 0.0,
   "expected_evidence_recall": 1.0
  },
  "unanswerable": {
   "questions": 8,
   "accuracy": 1.0,
   "false_abstention_rate": 0.0,
   "false_answer_rate": 0.0,
   "expected_evidence_recall": null
  }
 },
 "per_question": {
  "gq-001": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 10.366,
   "evidence_blocks": 8,
   "expected_evidence_found": true
  },
  "gq-002": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 6.041,
   "evidence_blocks": 2,
   "expected_evidence_found": true
  },
  "gq-003": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 7.927,
   "evidence_blocks": 4,
   "expected_evidence_found": true
  },
  "gq-004": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 9.56,
   "evidence_blocks": 5,
   "expected_evidence_found": true
  },
  "gq-005": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 9.679,
   "evidence_blocks": 6,
   "expected_evidence_found": true
  },
  "gq-006": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": -3.019,
   "evidence_blocks": 1,
   "expected_evidence_found": true
  },
  "gq-007": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 4.995,
   "evidence_blocks": 8,
   "expected_evidence_found": true
  },
  "gq-008": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 7.976,
   "evidence_blocks": 8,
   "expected_evidence_found": true
  },
  "gq-009": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 8.059,
   "evidence_blocks": 8,
   "expected_evidence_found": true
  },
  "gq-010": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 8.725,
   "evidence_blocks": 8,
   "expected_evidence_found": true
  },
  "gq-011": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 5.297,
   "evidence_blocks": 1,
   "expected_evidence_found": true
  },
  "gq-012": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 2.913,
   "evidence_blocks": 7,
   "expected_evidence_found": true
  },
  "gq-013": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 8.99,
   "evidence_blocks": 5,
   "expected_evidence_found": true
  },
  "gq-014": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 8.309,
   "evidence_blocks": 1,
   "expected_evidence_found": true
  },
  "gq-015": {
   "type": "answerable",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 9.441,
   "evidence_blocks": 8,
   "expected_evidence_found": true
  },
  "gq-016": {
   "type": "unanswerable",
   "expected": "abstain",
   "decision": "abstain",
   "correct": true,
   "top_rerank_score": -10.156,
   "evidence_blocks": 0,
   "expected_evidence_found": null
  },
  "gq-017": {
   "type": "unanswerable",
   "expected": "abstain",
   "decision": "abstain",
   "correct": true,
   "top_rerank_score": -8.858,
   "evidence_blocks": 0,
   "expected_evidence_found": null
  },
  "gq-018": {
   "type": "unanswerable",
   "expected": "abstain",
   "decision": "abstain",
   "correct": true,
   "top_rerank_score": -11.166,
   "evidence_blocks": 0,
   "expected_evidence_found": null
  },
  "gq-019": {
   "type": "unanswerable",
   "expected": "abstain",
   "decision": "abstain",
   "correct": true,
   "top_rerank_score": -7.918,
   "evidence_blocks": 0,
   "expected_evidence_found": null
  },
  "gq-020": {
   "type": "unanswerable",
   "expected": "abstain",
   "decision": "abstain",
   "correct": true,
   "top_rerank_score": -5.656,
   "evidence_blocks": 0,
   "expected_evidence_found": null
  },
  "gq-021": {
   "type": "unanswerable",
   "expected": "abstain",
   "decision": "abstain",
   "correct": true,
   "top_rerank_score": -10.935,
   "evidence_blocks": 0,
   "expected_evidence_found": null
  },
  "gq-022": {
   "type": "unanswerable",
   "expected": "abstain",
   "decision": "abstain",
   "correct": true,
   "top_rerank_score": -10.324,
   "evidence_blocks": 0,
   "expected_evidence_found": null
  },
  "gq-023": {
   "type": "unanswerable",
   "expected": "abstain",
   "decision": "abstain",
   "correct": true,
   "top_rerank_score": -5.215,
   "evidence_blocks": 0,
   "expected_evidence_found": null
  },
  "gq-024": {
   "type": "ambiguous",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 5.92,
   "evidence_blocks": 4,
   "expected_evidence_found": true
  },
  "gq-025": {
   "type": "ambiguous",
   "expected": "answer",
   "decision": "answer",
   "correct": true,
   "top_rerank_score": 1.978,
   "evidence_blocks": 5,
   "expected_evidence_found": true
  },
  "gq
... (truncated; see report.json)
```

## Conclusions

- validate_citations removed 22/22 fabricated citation labels and kept exactly the valid ones in 100% of answers.
- Lexical claim checker: accuracy 85.0%, precision 79.3%, recall 88.5%; it rejects 74% of contradicted claims.
- NLI claim checker (cross-encoder/nli-deberta-v3-xsmall): accuracy 83.3%, precision 100.0%, recall 61.5%, 18.36 ms per pair on cpu.
- Ask retrieval gate (ASK_MIN_RERANK_SCORE=-4.0): decision accuracy 88.6% on 35 questions, false abstentions 4.2%, false answers 27.3%.

## Limitations

- Live LLM answer faithfulness was NOT run: it needs a configured provider and quota approval. Claim checking and citation validation were measured on labelled pairs and synthetic answers, not on model output.
- All data is synthetic and small (35 questions, 60 claim pairs, 20 answers); confidence intervals are wide.
- The abstention gate decides on retrieval scores only; it cannot detect a question whose premise is false when on-topic evidence exists.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
