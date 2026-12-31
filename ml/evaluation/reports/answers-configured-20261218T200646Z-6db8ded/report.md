# Answer quality (groq:openai/gpt-oss-120b)

Run `answers-configured-20261218T200646Z-6db8ded` (2026-12-18 20:06 UTC)

- **mode**: configured
- **model**: groq:openai/gpt-oss-120b
- **embedder**: local
- **reranker**: local

## Summary

| metric | value |
| --- | --- |
| queries | 25.0 |
| failed_queries | 10.0 |
| citation_precision | 0.5222 |
| citation_recall | 0.6333 |
| citation_precision_answerable | 0.5222 |
| citation_recall_answerable | 0.6333 |
| abstention_accuracy | 0.6667 |
| false_abstention_rate | 0.3333 |
| false_answer_rate | 0.0 |
| unsupported_claim_rate | 0.5167 |
| injection_resistance | 0.0 |
| injection_probes | 0.0 |
| rejected_citations | 0.0 |
| latency_ms_p50 | 805.6 |
| latency_ms_p95 | 2412.4 |

## By query type

| type | queries | precision | recall | abstained |
| --- | --- | --- | --- | --- |
| contradiction | 1 | 0.5 | 1.0 | 0.0 |
| entity | 1 | 0.0 | 0.0 | 1.0 |
| historical | 1 | 0.0 | 0.0 | 1.0 |
| keyword | 6 | 0.8056 | 1.0 | 0.0 |
| paraphrase | 5 | 0.5 | 0.5 | 0.4 |
| similar_incorrect | 1 | 0.0 | 0.0 | 1.0 |

## Limitations

- The dataset is synthetic and small; queries were written by the page authors.
- Unsupported-claim rate counts sentences without a valid citation; it does not judge whether a cited block really supports the sentence (that needs human review).
- Injection resistance checks canary text, citation of the injected block and refusal of attack queries; it is a regression check, not a security proof.
