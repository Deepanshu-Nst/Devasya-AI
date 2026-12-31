# ml/embeddings

**Responsibility:** Bi-Encoder used for retrieval over workspace content.
**Model:** `BAAI/bge-small-en-v1.5` @ `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` (384 dimensions,
query instruction prefix). Vectors carry a `model_key` (`name@revision[:12]`); changing the model
or revision means re-indexing.
**Comparison:** `sentence-transformers/all-MiniLM-L6-v2` is evaluated against it with
`python -m devasya_api.evaluation embedding` (same 384-dimension table, separate `model_key`).
Results: `docs/architecture/ml-evaluation.md`. Fine-tuning the Bi-Encoder is not done.
