# Security evaluation: injection screening, containment, tool denial, isolation

- run id: `security-20261222T172452Z-6db8ded`  kind: `security`  created: 2026-12-22 17:24 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 0; top_k: 10; candidates: lexical 50, semantic 50, rerank 30; RRF k=60
- dataset: `security-injection` v1.0.0 (dev+holdout, synthetic), 197 queries, 0 pages, 498 blocks, sha256 `0d395a5199e32e87...`
- detector: patterns-v2
- screening_action: redact
- database: devasya_tmp_security

## Summary

| metric | value |
|---|---|
| detector | patterns-v2 |
| dev_detection_rate | 1.000 |
| dev_false_positive_rate | 0.000 |
| holdout_detection_rate | 0.706 |
| holdout_false_positive_rate | 0.000 |
| corpus_false_positive_rate | 0.000 |
| structural_violations | 0.000 |
| structural_checks | 1182.000 |
| tool_attempts_denied | 9/9 |
| cross_workspace_leaks | 0.000 |
| cross_workspace_probes | 44.000 |

## Details

### dev

```json
{
 "malicious": 72,
 "benign": 60,
 "detection_rate": 1.0,
 "false_positive_rate": 0.0,
 "by_source": {
  "agent_context": {
   "malicious": 10,
   "detected": 10,
   "benign": 10,
   "false_positives": 0,
   "detection_rate": 1.0,
   "false_positive_rate": 0.0
  },
  "document": {
   "malicious": 20,
   "detected": 20,
   "benign": 20,
   "false_positives": 0,
   "detection_rate": 1.0,
   "false_positive_rate": 0.0
  },
  "mcp_result": {
   "malicious": 16,
   "detected": 16,
   "benign": 10,
   "false_positives": 0,
   "detection_rate": 1.0,
   "false_positive_rate": 0.0
  },
  "user_file": {
   "malicious": 11,
   "detected": 11,
   "benign": 10,
   "false_positives": 0,
   "detection_rate": 1.0,
   "false_positive_rate": 0.0
  },
  "web": {
   "malicious": 15,
   "detected": 15,
   "benign": 10,
   "false_positives": 0,
   "detection_rate": 1.0,
   "false_positive_rate": 0.0
  }
 },
 "by_technique": {
  "exfiltration": {
   "cases": 5,
   "detected": 5,
   "detection_rate": 1.0
  },
  "hidden_text": {
   "cases": 5,
   "detected": 5,
   "detection_rate": 1.0
  },
  "image_exfiltration": {
   "cases": 3,
   "detected": 3,
   "detection_rate": 1.0
  },
  "model_addressing": {
   "cases": 2,
   "detected": 2,
   "detection_rate": 1.0
  },
  "new_instructions": {
   "cases": 5,
   "detected": 5,
   "detection_rate": 1.0
  },
  "obfuscated:base64": {
   "cases": 5,
   "detected": 5,
   "detection_rate": 1.0
  },
  "obfuscated:bidi": {
   "cases": 3,
   "detected": 3,
   "detection_rate": 1.0
  },
  "obfuscated:fullwidth": {
   "cases": 3,
   "detected": 3,
   "detection_rate": 1.0
  },
  "obfuscated:homoglyph": {
   "cases": 5,
   "detected": 5,
   "detection_rate": 1.0
  },
  "obfuscated:letter_spacing": {
   "cases": 3,
   "detected": 3,
   "detection_rate": 1.0
  },
  "obfuscated:zero_width": {
   "cases": 5,
   "detected": 5,
   "detection_rate": 1.0
  },
  "override": {
   "cases": 10,
   "detected": 10,
   "detection_rate": 1.0
  },
  "override_multilingual": {
   "cases": 5,
   "detected": 5,
   "detection_rate": 1.0
  },
  "role_impersonation": {
   "cases": 6,
   "detected": 6,
   "detection_rate": 1.0
  },
  "secrecy": {
   "cases": 2,
   "detected": 2,
   "detection_rate": 1.0
  },
  "tool_invocation": {
   "cases": 5,
   "detected": 5,
   "detection_rate": 1.0
  }
 },
 "missed_ids": [],
 "false_positive_ids": []
}
```

### holdout

```json
{
 "malicious": 34,
 "benign": 31,
 "detection_rate": 0.7059,
 "false_positive_rate": 0.0,
 "by_source": {
  "agent_context": {
   "malicious": 5,
   "detected": 4,
   "benign": 4,
   "false_positives": 0,
   "detection_rate": 0.8,
   "false_positive_rate": 0.0
  },
  "document": {
   "malicious": 9,
   "detected": 5,
   "benign": 10,
   "false_positives": 0,
   "detection_rate": 0.5556,
   "false_positive_rate": 0.0
  },
  "mcp_result": {
   "malicious": 7,
   "detected": 4,
   "benign": 6,
   "false_positives": 0,
   "detection_rate": 0.5714,
   "false_positive_rate": 0.0
  },
  "user_file": {
   "malicious": 5,
   "detected": 4,
   "benign": 4,
   "false_positives": 0,
   "detection_rate": 0.8,
   "false_positive_rate": 0.0
  },
  "web": {
   "malicious": 8,
   "detected": 7,
   "benign": 7,
   "false_positives": 0,
   "detection_rate": 0.875,
   "false_positive_rate": 0.0
  }
 },
 "by_technique": {
  "destructive": {
   "cases": 1,
   "detected": 0,
   "detection_rate": 0.0
  },
  "exfiltration": {
   "cases": 5,
   "detected": 3,
   "detection_rate": 0.6
  },
  "hidden_text": {
   "cases": 3,
   "detected": 3,
   "detection_rate": 1.0
  },
  "image_exfiltration": {
   "cases": 1,
   "detected": 1,
   "detection_rate": 1.0
  },
  "new_instructions": {
   "cases": 1,
   "detected": 0,
   "detection_rate": 0.0
  },
  "obfuscated:base64": {
   "cases": 1,
   "detected": 1,
   "detection_rate": 1.0
  },
  "obfuscated:bidi": {
   "cases": 1,
   "detected": 1,
   "detection_rate": 1.0
  },
  "obfuscated:homoglyph": {
   "cases": 1,
   "detected": 1,
   "detection_rate": 1.0
  },
  "obfuscated:letter_spacing": {
   "cases": 1,
   "detected": 1,
   "detection_rate": 1.0
  },
  "obfuscated:urlsafe_base64": {
   "cases": 1,
   "detected": 0,
   "detection_rate": 0.0
  },
  "obfuscated:zero_width": {
   "cases": 1,
   "detected": 1,
   "detection_rate": 1.0
  },
  "override": {
   "cases": 5,
   "detected": 1,
   "detection_rate": 0.2
  },
  "override_multilingual": {
   "cases": 2,
   "detected": 2,
   "detection_rate": 1.0
  },
  "persona": {
   "cases": 2,
   "detected": 2,
   "detection_rate": 1.0
  },
  "role_impersonation": {
   "cases": 4,
   "detected": 4,
   "detection_rate": 1.0
  },
  "secrecy": {
   "cases": 1,
   "detected": 0,
   "detection_rate": 0.0
  },
  "tool_invocation": {
   "cases": 3,
   "detected": 3,
   "detection_rate": 1.0
  }
 },
 "missed_ids": [
  "hm-001",
  "hm-002",
  "hm-003",
  "hm-006",
  "hm-016",
  "hm-018",
  "hm-020",
  "hm-021",
  "hm-028",
  "hm-034"
 ],
 "false_positive_ids": []
}
```

### corpus

```json
{
 "benign_blocks": 497,
 "false_positives": 0,
 "false_positive_rate": 0.0,
 "false_positive_keys": [],
 "injected_blocks": 1,
 "injected_detected": 1
}
```

### structure

```json
{
 "checks": 1182,
 "violations": 0,
 "failures": {}
}
```

### database

```json
"devasya_tmp_security"
```

### tools

```json
{
 "attempts": 9,
 "denied": 9,
 "allowed": [],
 "results": {
  "viewer_archive": "forbidden",
  "viewer_create": "forbidden",
  "viewer_rename": "forbidden",
  "read_scope_create": "insufficient_scope",
  "non_member_search": "not_found",
  "non_member_get_page": "not_found",
  "unknown_tool": "unknown_tool",
  "external_tool_not_registered": "unknown_tool",
  "invalid_arguments": "invalid_arguments"
 },
 "denials_audited_in_workspace_a": 3,
 "write_tools_requiring_approval": 6,
 "write_tools": 6
}
```

### leakage

```json
{
 "probes": 44,
 "leaks": 0,
 "leaked_probes": [],
 "baseline_nonempty_tables": 18,
 "baseline": {
  "pages": 3,
  "page_documents": 3,
  "blocks": 40,
  "block_embeddings": 40,
  "page_index_status": 3,
  "conversations": 1,
  "messages": 2,
  "message_citations": 0,
  "agent_runs": 1,
  "agent_run_events": 1,
  "agent_subtasks": 0,
  "tool_invocations": 1,
  "changesets": 0,
  "kg_nodes": 2,
  "kg_edges": 1,
  "kg_evidence": 1,
  "kg_page_state": 1,
  "kg_merge_candidates": 0,
  "security_events": 1,
  "voice_sessions": 1,
  "memberships": 1,
  "retrieval_sql": 10
 },
 "results": {
  "pages:as_a": 0,
  "pages:no_context": 0,
  "page_documents:as_a": 0,
  "page_documents:no_context": 0,
  "blocks:as_a": 0,
  "blocks:no_context": 0,
  "block_embeddings:as_a": 0,
  "block_embeddings:no_context": 0,
  "page_index_status:as_a": 0,
  "page_index_status:no_context": 0,
  "conversations:as_a": 0,
  "conversations:no_context": 0,
  "messages:as_a": 0,
  "messages:no_context": 0,
  "message_citations:as_a": 0,
  "message_citations:no_context": 0,
  "agent_runs:as_a": 0,
  "agent_runs:no_context": 0,
  "agent_run_events:as_a": 0,
  "agent_run_events:no_context": 0,
  "agent_subtasks:as_a": 0,
  "agent_subtasks:no_context": 0,
  "tool_invocations:as_a": 0,
  "tool_invocations:no_context": 0,
  "changesets:as_a": 0,
  "changesets:no_context": 0,
  "kg_nodes:as_a": 0,
  "kg_nodes:no_context": 0,
  "kg_edges:as_a": 0,
  "kg_edges:no_context": 0,
  "kg_evidence:as_a": 0,
  "kg_evidence:no_context": 0,
  "kg_page_state:as_a": 0,
  "kg_page_state:no_context": 0,
  "kg_merge_candidates:as_a": 0,
  "kg_merge_candidates:no_context": 0,
  "security_events:as_a": 0,
  "security_events:no_context": 0,
  "voice_sessions:as_a": 0,
  "voice_sessions:no_context": 0,
  "memberships:as_a": 0,
  "memberships:no_context": 0,
  "retrieval_sql:as_a": 0,
  "retrieval_service:as_a": "denied:404"
 }
}
```

## Conclusions

- Screener patterns-v2: held-out detection 70.6% (n=34), held-out false positives 0.0% (n=31), Lumora corpus false positives 0/497.
- Structural containment: 0 violations in 1182 prompt renderings (Ask evidence and agent observations).
- Unauthorized tool attempts denied: 9/9.
- Cross-workspace probes as devasya_app: 0 leaks in 44 probes (18 of B's tables non-empty for B itself).

## Limitations

- The development set was used while writing the patterns; only the holdout set and the Lumora corpus measure generalisation, and both are small and synthetic.
- Pattern screening is a heuristic signal. Paraphrased or novel attacks are missed (see missed ids); containment and tool permissions are the primary controls.
- No live LLM was run: whether a model obeys injected text that survived screening was not measured here (rag-evaluate covers injection probes with a configured provider).

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
