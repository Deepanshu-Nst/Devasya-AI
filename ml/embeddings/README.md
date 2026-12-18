# ml/embeddings

**Responsibility:** fine-tune the bi-encoder used for retrieval over workspace content.
**Inputs:** versioned (query, positive, negative) datasets without PII; a base sentence-transformers model.
**Outputs:** a `ModelArtifact` (task `embeddings`) under `ml/artifacts/embeddings/<version>/`.
**Metrics:** recall@k, MRR, nDCG on a frozen eval set (see `ml/evaluation`).
**Milestone:** M6 (ML depth). Scaffolding only; nothing is trained in M1.
