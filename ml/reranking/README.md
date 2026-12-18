# ml/reranking

**Responsibility:** evaluate (and later fine-tune) cross-encoder rerankers for retrieval results.
**Inputs:** frozen retrieval eval sets with candidate lists.
**Outputs:** evaluation reports; `ModelArtifact` (task `reranking`) if a model is fine-tuned.
**Metrics:** nDCG@k, MRR, latency per candidate batch.
**Milestone:** evaluation in M3 (Ask), fine-tuning in M6. Scaffolding only.
