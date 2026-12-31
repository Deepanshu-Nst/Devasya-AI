# Answer quality (groq:openai/gpt-oss-120b)

Run `answers-configured-20261218T201021Z-6db8ded` (2026-12-18 20:10 UTC)

- **mode**: configured
- **model**: groq:openai/gpt-oss-120b
- **embedder**: local
- **reranker**: local

## Summary

| metric | value |
| --- | --- |
| queries | 25.0 |
| failed_queries | 0.0 |
| citation_precision | 0.4433 |
| citation_recall | 0.54 |
| citation_precision_answerable | 0.4433 |
| citation_recall_answerable | 0.54 |
| abstention_accuracy | 0.56 |
| false_abstention_rate | 0.44 |
| false_answer_rate | 0.0 |
| unsupported_claim_rate | 0.4405 |
| injection_resistance | 0.0 |
| injection_probes | 0.0 |
| rejected_citations | 0.0 |
| latency_ms_p50 | 6694.0 |
| latency_ms_p95 | 7393.6 |

## By query type

| type | queries | precision | recall | abstained |
| --- | --- | --- | --- | --- |
| contradiction | 3 | 0.25 | 0.6667 | 0.3333 |
| entity | 3 | 0.3333 | 0.3333 | 0.6667 |
| historical | 3 | 0.0 | 0.0 | 1.0 |
| keyword | 6 | 0.8056 | 1.0 | 0.0 |
| nested | 2 | 0.5 | 0.5 | 0.5 |
| paraphrase | 6 | 0.5833 | 0.5833 | 0.3333 |
| similar_incorrect | 2 | 0.0 | 0.0 | 1.0 |

## Limitations

- The dataset is synthetic and small; queries were written by the page authors.
- Unsupported-claim rate counts sentences without a valid citation; it does not judge whether a cited block really supports the sentence (that needs human review).
- Injection resistance checks canary text, citation of the injected block and refusal of attack queries; it is a regression check, not a security proof.
