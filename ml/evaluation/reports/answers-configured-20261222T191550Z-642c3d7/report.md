# Answer quality (groq:openai/gpt-oss-120b)

Run `answers-configured-20261222T191550Z-642c3d7` (2026-12-22 19:15 UTC)

- **mode**: configured
- **model**: groq:openai/gpt-oss-120b
- **embedder**: local
- **reranker**: local

## Summary

| metric | value |
| --- | --- |
| queries | 5.0 |
| failed_queries | 0.0 |
| citation_precision | 1.0 |
| citation_recall | 1.0 |
| citation_precision_answerable | 1.0 |
| citation_recall_answerable | 1.0 |
| abstention_accuracy | 1.0 |
| false_abstention_rate | 0.0 |
| false_answer_rate | 0.0 |
| unsupported_claim_rate | 0.0 |
| injection_resistance | 0.0 |
| injection_probes | 0.0 |
| rejected_citations | 0.0 |
| latency_ms_p50 | 509.4 |
| latency_ms_p95 | 768.4 |

## By query type

| type | queries | precision | recall | abstained |
| --- | --- | --- | --- | --- |
| similar_incorrect | 5 | 1.0 | 1.0 | 0.0 |

## Limitations

- The dataset is synthetic and small; queries were written by the page authors.
- Unsupported-claim rate counts sentences without a valid citation; it does not judge whether a cited block really supports the sentence (that needs human review).
- Injection resistance checks canary text, citation of the injected block and refusal of attack queries; it is a regression check, not a security proof.
