# ml/training

**Responsibility:** training entrypoints (seeding, logging, artifact writing). Kept separate from evaluation.
**Inputs:** the TRAIN split of `workspace-eval` v1.0.0 and a JSON config.
**Outputs:** a `ModelArtifact` (`artifact.json`, weights hash, git sha, metrics) in the git-ignored
`ml/artifacts/reranking/<version>/`, plus a `reranker-training-*` report in `ml/evaluation/reports/`.

```sh
cd ml && uv run python -m devasya_ml.training.reranker --config training/reranker.config.json
```

`reranker.config.json` pins the base model revision, seed, epochs, batch size, learning rate and
negative mining. The pipeline refuses to run if the TRAIN split fails validation, does not match
its manifest hash, or shares pages, query text or block text with the eval split. Artifacts are
immutable: bump `version` to train again. Evaluate the artifact on the eval split with
`python -m devasya_api.evaluation reranker --finetuned <dir>`. Never train on eval queries.

## M6–M8

- `embeddings.config.json` → `python -m devasya_ml.training.embeddings` (contrastive
  MultipleNegativesRankingLoss with mined hard negatives, TRAIN split + synthetic TRAIN-page
  queries) and `python -m devasya_ml.training.embeddings_eval` (base vs fine-tuned on eval).
- `classifier.config.json` → `python -m devasya_ml.classification.train`.
- `graph_ml.config.json` → `python -m devasya_ml.graph.evaluate --graph <export.json>`.

Results and run ids: `docs/architecture/model-training.md`.
