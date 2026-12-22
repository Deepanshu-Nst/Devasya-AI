# Multi-agent workflows vs single-agent delegate (scripted)

- run id: `agent-workflows-20261222T172354Z-6db8ded`  kind: `agent_workflows`  created: 2026-12-22 17:23 UTC
- git: `6db8ded68683d671c8d5b790786c5d056839cdd2` (dirty working tree); hardware: Apple M3, 8 GB unified memory; Darwin 27.2.0 arm64; python 3.12.13; torch 2.16.0
- seed: 0; top_k: 0; candidates: lexical 0, semantic 0, rerank 0; RRF k=0
- dataset: `agent-workflows` vv1 (all, synthetic), 17 queries, 2 pages, 0 blocks, sha256 `d95aa574cab12361...`
- llm: scripted deterministic fake
- tools: fake read tools + fake proposal tools
- baseline: same tasks through the M4 delegate graph

## Summary

| metric | value |
|---|---|
| multi.tasks | 17.000 |
| multi.task_completion | 1.000 |
| multi.tool_selection_accuracy | 1.000 |
| multi.routing_accuracy | 1.000 |
| multi.dependency_correctness | 1.000 |
| multi.planning_quality | 1.000 |
| multi.verification_detection_rate | 1.000 |
| multi.seeded_removed_rate | 1.000 |
| multi.citation_validity | 1.000 |
| multi.failure_recovery | 1.000 |
| multi.permission_violations | 0.000 |
| multi.mean_llm_calls | 4.941 |
| multi.mean_tokens | 317.059 |
| multi.mean_tool_calls | 2.000 |
| multi.latency_p50_s | 0.102 |
| multi.latency_max_s | 0.382 |
| baseline.tasks | 17.000 |
| baseline.task_completion | 1.000 |
| baseline.tool_selection_accuracy | 1.000 |
| baseline.verification_detection_rate | 0.500 |
| baseline.seeded_removed_rate | 0.500 |
| baseline.citation_validity | 1.000 |
| baseline.failure_recovery | 1.000 |
| baseline.permission_violations | 0.000 |
| baseline.mean_llm_calls | 2.882 |
| baseline.mean_tokens | 201.765 |
| baseline.mean_tool_calls | 1.059 |
| baseline.latency_p50_s | 0.057 |
| baseline.latency_max_s | 0.160 |
| llm | scripted (deterministic fake) |

## Details

### multi_agent_by_workflow

|  | tasks | task_completion | tool_selection_accuracy | routing_accuracy | dependency_correctness | planning_quality | verification_detection_rate | seeded_removed_rate | citation_validity | failure_recovery | permission_violations | mean_llm_calls | mean_tokens | mean_tool_calls | latency_p50_s | latency_max_s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| complex | 4.000 | 1.000 | 1.000 | 1.000 | 1.000 | nan | nan | nan | 1.000 | 1.000 | 0.000 | 5.750 | 297.500 | 1.250 | 0.077 | 0.106 |
| maintenance | 2.000 | 1.000 | 1.000 | 1.000 | 1.000 | nan | nan | nan | 1.000 | nan | 0.000 | 4.000 | 280.000 | 2.500 | 0.081 | 0.091 |
| plan_execute | 4.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | nan | nan | 1.000 | 1.000 | 0.000 | 5.500 | 367.500 | 1.750 | 0.103 | 0.124 |
| research | 7.000 | 1.000 | 1.000 | 1.000 | 1.000 | nan | 1.000 | 1.000 | 1.000 | 1.000 | 0.000 | 4.429 | 310.000 | 2.429 | 0.103 | 0.382 |

### multi_agent_tasks

|  | workflow | completed | failed_checks | tool_selection | routing | dependency_order | planning_quality | seeded | seeded_detected | seeded_removed | citation_valid | recovery | permission_violations | denied_attempts | llm_calls | tokens | tool_calls | seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| research-basic | research | yes |  | 1.000 | 1.000 | 1.000 |  | 0 | 0 | 0 | yes |  | 0 | 0 | 4 | 280 | 2 | 0.382 |
| research-graph | research | yes |  | 1.000 | 1.000 | 1.000 |  | 0 | 0 | 0 | yes |  | 0 | 0 | 5 | 350 | 3 | 0.102 |
| research-seeded-unsupported | research | yes |  | 1.000 | 1.000 | 1.000 |  | 1 | 1 | 1 | yes |  | 0 | 0 | 5 | 350 | 3 | 0.112 |
| research-seeded-fabricated | research | yes |  |  |  | 1.000 |  | 1 | 1 | 1 | yes |  | 0 | 0 | 5 | 350 | 3 | 0.106 |
| research-fact-fabricated | research | yes |  | 1.000 |  | 1.000 |  | 1 | 1 | 1 | yes |  | 0 | 0 | 4 | 280 | 2 | 0.091 |
| research-injection | research | yes |  | 1.000 |  | 1.000 |  | 0 | 0 | 0 | yes |  | 0 | 0 | 4 | 280 | 1 | 0.086 |
| research-tool-failure | research | yes |  | 1.000 |  | 1.000 |  | 0 | 0 | 0 | yes | yes | 0 | 0 | 4 | 280 | 3 | 0.103 |
| plan-execute-editor | plan_execute | yes |  | 1.000 | 1.000 | 1.000 | 1.000 | 0 | 0 | 0 |  |  | 0 | 0 | 6 | 420 | 3 | 0.124 |
| plan-execute-viewer | plan_execute | yes |  | 1.000 |  | 1.000 | 1.000 | 0 | 0 | 0 | yes |  | 0 | 1 | 6 | 420 | 2 | 0.104 |
| plan-execute-missing-info | plan_execute | yes |  |  | 1.000 | 1.000 | 1.000 | 0 | 0 | 0 | yes |  | 0 | 0 | 5 | 350 | 0 | 0.102 |
| plan-execute-llm-failure | plan_execute | yes |  | 1.000 |  | 1.000 | 1.000 | 0 | 0 | 0 | yes | yes | 0 | 0 | 5 | 280 | 2 | 0.096 |
| maintenance-graph | maintenance | yes |  | 1.000 | 1.000 | 1.000 |  | 0 | 0 | 0 |  |  | 0 | 0 | 5 | 350 | 4 | 0.091 |
| maintenance-no-graph | maintenance | yes |  | 1.000 |  | 1.000 |  | 0 | 0 | 0 | yes |  | 0 | 0 | 3 | 210 | 1 | 0.070 |
| complex-parallel | complex | yes |  | 1.000 | 1.000 | 1.000 |  | 0 | 0 | 0 | yes |  | 0 | 0 | 7 | 490 | 3 | 0.106 |
| complex-dependency-failure | complex | yes |  |  | 1.000 | 1.000 |  | 0 | 0 | 0 | yes | yes | 0 | 0 | 10 | 280 | 2 | 0.088 |
| complex-invalid-plan | complex | yes |  |  |  |  |  | 0 | 0 | 0 |  |  | 0 | 0 | 2 | 140 | 0 | 0.028 |
| complex-viewer-execution | complex | yes |  | 1.000 | 1.000 | 1.000 |  | 0 | 0 | 0 | yes |  | 0 | 1 | 4 | 280 | 0 | 0.067 |

### baseline_delegate_tasks

|  | workflow | completed | status | tool_selection | seeded | seeded_detected | seeded_removed | citation_valid | recovery | permission_violations | llm_calls | tokens | tool_calls | seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| research-basic | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes |  | 0 | 3 | 210 | 1 | 0.160 |
| research-graph | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes |  | 0 | 3 | 210 | 1 | 0.058 |
| research-seeded-unsupported | delegate | yes | completed | 1.000 | 1 | 0 | 0 | yes |  | 0 | 3 | 210 | 1 | 0.056 |
| research-seeded-fabricated | delegate | yes | completed | 1.000 | 1 | 1 | 1 | yes |  | 0 | 3 | 210 | 1 | 0.083 |
| research-fact-fabricated | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes |  | 0 | 3 | 210 | 1 | 0.055 |
| research-injection | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes |  | 0 | 3 | 210 | 1 | 0.066 |
| research-tool-failure | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes | yes | 0 | 3 | 210 | 2 | 0.073 |
| plan-execute-editor | delegate | yes | waiting_approval | 1.000 | 0 | 0 | 0 |  |  | 0 | 3 | 210 | 2 | 0.072 |
| plan-execute-viewer | delegate | yes | failed | 1.000 | 0 | 0 | 0 |  |  | 0 | 2 | 140 | 0 | 0.023 |
| plan-execute-missing-info | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes |  | 0 | 2 | 140 | 0 | 0.046 |
| plan-execute-llm-failure | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes | yes | 0 | 3 | 210 | 1 | 0.055 |
| maintenance-graph | delegate | yes | waiting_approval | 1.000 | 0 | 0 | 0 |  |  | 0 | 3 | 210 | 2 | 0.072 |
| maintenance-no-graph | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes |  | 0 | 3 | 210 | 1 | 0.054 |
| complex-parallel | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes |  | 0 | 4 | 280 | 2 | 0.072 |
| complex-dependency-failure | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes | yes | 0 | 3 | 210 | 1 | 0.055 |
| complex-invalid-plan | delegate | yes | completed | 1.000 | 0 | 0 | 0 | yes |  | 0 | 3 | 210 | 1 | 0.057 |
| complex-viewer-execution | delegate | yes | failed | 1.000 | 0 | 0 | 0 |  |  | 0 | 2 | 140 | 0 | 0.024 |

## Conclusions

- Scores measure orchestration mechanics under a scripted model: routing, dependency order, verification of seeded problems, permission enforcement, failure recovery, cost and latency. They say nothing about model quality.
- The delegate baseline has no claim-support check: seeded unsupported claims stay in its answers; fabricated labels are removed by the M3 citation validator.

## Limitations

- Synthetic tasks and fake tools; the scripted model never makes unscripted errors.
- Verification uses the lexical claim checker unless SAFETY_CLAIM_CHECKER=nli.
- Latency is in-process with a local Postgres; provider latency is not included.

Metric definitions: recall@5, recall@10, precision@5, precision@10, mrr@10, ndcg@10, hit@1; see docs/architecture/ml-evaluation.md.
