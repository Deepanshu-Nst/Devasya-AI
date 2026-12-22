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
M6–M8 add `src/devasya_ml/registry.py` (artifact listing and checksums),
`src/devasya_ml/classification/` (content-type classifier), `src/devasya_ml/fairness/`
(name-origin groups, counterfactual substitution) and `src/devasya_ml/graph/` (link prediction).
Milestones follow `docs/PRODUCT_SPEC.md`. M3 adds the evaluation dataset, metrics, report
artifacts and the reranker fine-tuning pipeline (`src/devasya_ml/evaluation`, `training`).

## Setup

```sh
uv sync                    # core + dev only (pydantic, ruff, pytest, mypy)
uv sync --extra train      # torch, sentence-transformers, transformers, datasets, lightgbm, scikit-learn
uv sync --extra speech     # faster-whisper
uv sync --extra inference  # torch + sentence-transformers (model wrappers, reranker training)
```

Checks: `uv run ruff check .`, `uv run mypy src`, `uv run pytest`.

## Evaluation and training (M3)

See `evaluation/README.md` and `training/README.md`. Dataset check:
`uv run python -m devasya_ml.evaluation.corpus.build --check`. Reranker training:
`uv run python -m devasya_ml.training.reranker`.

## Models (M6–M8)

Docs: `docs/architecture/model-training.md` (pipelines, datasets, results) and
`docs/architecture/model-registry.md` (artifact layout, checksums, adapters). From the repo root:

```sh
make model-registry                 # list + verify ml/artifacts
make embedding-train                # bge-small contrastive fine-tune + eval-split comparison
make classifier-dataset-check       # content-types v1 regenerates byte for byte
make classifier-train               # MiniLM content-type classifier
make classifier-evaluate            # vs majority and TF-IDF+LR (needs the `train` extra)
make fairness-evaluate              # counterfactual name substitution
make graph-ml-evaluate GRAPH=<export.json>   # heuristics vs GraphSAGE
```
