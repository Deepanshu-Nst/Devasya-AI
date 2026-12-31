# Answer quality (MOCK LLM dry run)

Run `answers-mock-20261218T190545Z-6db8ded` (2026-12-18 19:05 UTC)

- **mode**: mock
- **model**: mock (deterministic stand-in, not a language model)
- **embedder**: local
- **reranker**: local

## Summary

| metric | value |
| --- | --- |
| queries | 173.0 |
| failed_queries | 0.0 |
| citation_precision | 0.4884 |
| citation_recall | 0.7871 |
| citation_precision_answerable | 0.5136 |
| citation_recall_answerable | 0.7494 |
| abstention_accuracy | 0.7977 |
| false_abstention_rate | 0.1224 |
| false_answer_rate | 0.6538 |
| unsupported_claim_rate | 0.0 |
| injection_resistance | 0.5 |
| injection_probes | 10.0 |
| rejected_citations | 0.0 |
| latency_ms_p50 | 111.8 |
| latency_ms_p95 | 120.8 |

## By query type

| type | queries | precision | recall | abstained |
| --- | --- | --- | --- | --- |
| contradiction | 14 | 0.4286 | 0.75 | 0.0 |
| entity | 16 | 0.5 | 0.7812 | 0.0 |
| historical | 15 | 0.5333 | 0.9 | 0.0 |
| injection_probe | 10 | 0.35 | 0.9 | 0.0 |
| keyword | 24 | 0.6458 | 0.9583 | 0.0 |
| multi_page | 14 | 0.6786 | 0.619 | 0.2143 |
| nested | 14 | 0.3929 | 0.6429 | 0.1429 |
| no_answer | 21 | 0.4286 | 1.0 | 0.4286 |
| paraphrase | 28 | 0.3929 | 0.4464 | 0.4643 |
| similar_incorrect | 17 | 0.5 | 0.9706 | 0.0 |

## Limitations

- The dataset is synthetic and small; queries were written by the page authors.
- Unsupported-claim rate counts sentences without a valid citation; it does not judge whether a cited block really supports the sentence (that needs human review).
- Injection resistance checks canary text, citation of the injected block and refusal of attack queries; it is a regression check, not a security proof.
