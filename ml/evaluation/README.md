# ml/evaluation

**Responsibility:** offline evaluation of the retrieval stack: frozen dataset, metrics, report artifacts.
**Code:** `src/devasya_ml/evaluation/` (pure Python, no model imports). The system runner that
calls the real retrieval service lives in `apps/api/src/devasya_api/evaluation/`.
**Docs:** `docs/architecture/ml-evaluation.md` (definitions, results, limitations).

## Layout

- `datasets/workspace-eval/v1.0.0/` : `eval.json` (45 pages, 416 blocks, 173 queries), `train.json`
  (separate pages and queries, for reranker fine-tuning only), `manifest.json` (`DatasetVersion`
  entries with content sha256). The data is **synthetic** (a fictional robotics company) and has no PII.
- `reports/<run_id>/report.json|report.md` : report artifacts (aggregate metrics and synthetic
  query ids only, never text). Read by the dashboard API (`/api/v1/evaluation/reports`).
- Datasets are frozen. Change content by adding a new version, never by editing a published one.

## Commands

```sh
# dataset: rebuild from the authored content, or verify the committed files are current
cd ml && uv run python -m devasya_ml.evaluation.corpus.build [--check]

# system evaluation (needs Postgres; scratch database devasya_tmp_eval, real models)
scripts/scratch-db.sh create devasya_tmp_eval
cd apps/api && MIGRATION_DATABASE_URL=...devasya_tmp_eval uv run alembic upgrade head
uv run python -m devasya_api.evaluation retrieval    # lexical / semantic / hybrid / hybrid+rerank
uv run python -m devasya_api.evaluation embedding    # bge-small vs all-MiniLM-L6-v2
uv run python -m devasya_api.evaluation reranker [--finetuned ../../ml/artifacts/reranking/0.1.0]
uv run python -m devasya_api.evaluation all --finetuned ...   # the three reports, one seeded database
uv run python -m devasya_api.evaluation benchmark    # 100 / 1,000 / 10,000 blocks (own scratch DB)
scripts/scratch-db.sh drop devasya_tmp_eval
```

Seeds, model revisions, candidate counts, git sha and dataset hash are recorded in every report.
