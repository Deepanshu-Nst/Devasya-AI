# ml

Training and offline evaluation for DEVASYA. Separate uv project (`devasya-ml`, Python 3.12).

## Boundaries

- Training and evaluation live here; serving lives in `apps/api`.
- The API consumes only versioned artifacts (`ModelArtifact`, registry layout
  `ml/artifacts/<task>/<version>/`). It never imports this package's training code.
- No weights in git. `ml/artifacts/` is git-ignored.
- No PII in datasets. Eval datasets are frozen and versioned (`DatasetVersion`).
- Fallbacks to zero vectors or dummy models are forbidden. Missing or invalid artifacts raise.

## Layout

`embeddings/`, `auto_filing/`, `entity_resolution/`, `reranking/`, `speech/`, `training/`, `evaluation/`
(each has a README), plus `src/devasya_ml/common/` (artifact and dataset models) and `tests/`.
Milestones follow `docs/PRODUCT_SPEC.md`; everything here is scaffolding in M1.

## Setup

```sh
uv sync                    # core + dev only (pydantic, ruff, pytest, mypy)
uv sync --extra train      # torch, sentence-transformers, transformers, datasets, lightgbm, scikit-learn
uv sync --extra speech     # faster-whisper
```

Checks: `uv run ruff check .`, `uv run mypy src`, `uv run pytest`.
