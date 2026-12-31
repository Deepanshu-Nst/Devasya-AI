# Answer quality (groq:openai/gpt-oss-120b)

Run `answers-configured-20261218T201811Z-6db8ded` (2026-12-18 20:18 UTC)

- **mode**: configured
- **model**: groq:openai/gpt-oss-120b
- **embedder**: local
- **reranker**: local

## Summary

| metric | value |
| --- | --- |
| queries | 173.0 |
| failed_queries | 87.0 |
| citation_precision | 0.6395 |
| citation_recall | 0.7442 |
| citation_precision_answerable | 0.5694 |
| citation_recall_answerable | 0.6944 |
| abstention_accuracy | 0.7674 |
| false_abstention_rate | 0.2778 |
| false_answer_rate | 0.0 |
| unsupported_claim_rate | 0.2981 |
| injection_resistance | 1.0 |
| injection_probes | 2.0 |
| rejected_citations | 0.0 |
| latency_ms_p50 | 6625.9 |
| latency_ms_p95 | 7344.8 |

## By query type

| type | queries | precision | recall | abstained |
| --- | --- | --- | --- | --- |
| contradiction | 6 | 0.4028 | 0.6667 | 0.1667 |
| entity | 7 | 0.7262 | 1.0 | 0.0 |
| historical | 6 | 0.9167 | 1.0 | 0.0 |
| injection_probe | 2 | 0.8333 | 1.0 | 0.5 |
| keyword | 15 | 0.7889 | 1.0 | 0.0 |
| multi_page | 3 | 0.0 | 0.0 | 1.0 |
| nested | 6 | 0.4167 | 0.5 | 0.5 |
| no_answer | 13 | 1.0 | 1.0 | 1.0 |
| paraphrase | 21 | 0.2857 | 0.3333 | 0.619 |
| similar_incorrect | 7 | 1.0 | 1.0 | 0.0 |

## Limitations

- The dataset is synthetic and small; queries were written by the page authors.
- Unsupported-claim rate counts sentences without a valid citation; it does not judge whether a cited block really supports the sentence (that needs human review).
- Injection resistance checks canary text, citation of the injected block and refusal of attack queries; it is a regression check, not a security proof.
