# ml/reranking

**Responsibility:** Cross-Encoder reranker used by hybrid retrieval, its evaluation and fine-tuning.
**Code:** `src/devasya_ml/reranking/` (serving wrapper, shared with the API),
`src/devasya_ml/training/reranker.py` (fine-tuning).
**Model:** `cross-encoder/ms-marco-MiniLM-L-6-v2` @ `233902d25c440f23af6f7d6e94d2946bac0bee0a`;
the API reranks the top 30 fused candidates.
**Results and fine-tuning status:** see `docs/architecture/reranking.md` and the reports in
`ml/evaluation/reports/`.
