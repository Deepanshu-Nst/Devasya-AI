# Answer quality (groq:openai/gpt-oss-120b)

Run `answers-configured-20261222T192833Z-ec58db1` (2026-12-22 19:28 UTC)

- **mode**: configured
- **model**: groq:openai/gpt-oss-120b
- **embedder**: local
- **reranker**: local

## Summary

| metric | value |
| --- | --- |
| queries | 12.0 |
| failed_queries | 1.0 |
| citation_precision | 0.8182 |
| citation_recall | 0.8182 |
| citation_precision_answerable | 0.8182 |
| citation_recall_answerable | 0.8182 |
| abstention_accuracy | 0.8182 |
| false_abstention_rate | 0.1818 |
| false_answer_rate | 0.0 |
| unsupported_claim_rate | 0.2593 |
| injection_resistance | 0.0 |
| injection_probes | 0.0 |
| rejected_citations | 0.0 |
| latency_ms_p50 | 498.3 |
| latency_ms_p95 | 857.4 |

## By query type

| type | queries | precision | recall | abstained |
| --- | --- | --- | --- | --- |
| entity | 2 | 1.0 | 1.0 | 0.0 |
| historical | 3 | 1.0 | 1.0 | 0.0 |
| keyword | 2 | 1.0 | 1.0 | 0.0 |
| nested | 1 | 1.0 | 1.0 | 0.0 |
| paraphrase | 3 | 0.3333 | 0.3333 | 0.6667 |

## Limitations

- The dataset is synthetic and small; queries were written by the page authors.
- Unsupported-claim rate counts sentences without a valid citation; it does not judge whether a cited block really supports the sentence (that needs human review).
- Injection resistance checks canary text, citation of the injected block and refusal of attack queries; it is a regression check, not a security proof.
