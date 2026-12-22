# Model registry and adapters

How fine-tuned models are stored, verified, versioned and loaded by the API. Training
pipelines and results: [model-training.md](model-training.md).

## Artifact layout

Artifacts live in `ml/artifacts/` (git-ignored; weights never go into Git):

```
ml/artifacts/<task>/<version>/
  artifact.json        ModelArtifact: name, version, task, base_model, dataset_version,
                       metrics, created_at, git_sha, weights_sha256
  train_config.json    the validated training config used
  training_summary.json  per-epoch history, counts, duration (where produced)
  <weights>            the checksummed primary weights file
  ...                  model-specific files (tokenizer, config.json, labels.json, ...)
ml/artifacts/_checkpoints/   training checkpoints (ignored by the registry)
```

| task              | producer                          | files besides the metadata                                                    | adapter / consumer                             |
| ----------------- | --------------------------------- | ----------------------------------------------------------------------------- | ---------------------------------------------- |
| `reranking`       | `devasya_ml.training.reranker`    | sentence-transformers Cross-Encoder                                           | `build_reranker` (`RERANKER_ARTIFACT_DIR`)     |
| `embeddings`      | `devasya_ml.training.embeddings`  | sentence-transformers Bi-Encoder (Transformer, CLS pooling, Normalize)        | `build_embedder` (`EMBEDDING_ARTIFACT_DIR`)    |
| `classification`  | `devasya_ml.classification.train` | `config.json`, tokenizer, `labels.json`, `model.safetensors` (encoder + head) | `build_classifier` (`CLASSIFIER_ARTIFACT_DIR`) |
| `link_prediction` | `devasya_ml.graph.evaluate`       | `model.safetensors`, `node_types.json`                                        | offline only (no API adapter)                  |

Current artifacts (`make model-registry`): `reranking/0.1.0`
(`reranker-minilm-l6-lumora`), `embeddings/0.1.0` (`bge-small-lumora`),
`classification/0.1.0` (`content-type-minilm`); all valid. `link_prediction/0.1.0` is created
by the first real `make graph-ml-evaluate` run.

## Checksums and validity

`devasya_ml.registry` (pure Python, no torch import):

- The **primary weights file** is the largest top-level `*.safetensors` file, or the largest
  `*.pt` file when there is none. `weights_sha256` in `artifact.json` must equal its sha256
  (streamed in 1 MiB chunks).
- A record is `valid` only when `artifact.json` parses as `ModelArtifact`, the task matches
  the expected task (adapter) or the `<task>` directory (listing), the directory name equals
  the version, a weights file exists and the checksum matches. Otherwise `problem` says why
  (`artifact.json not found`, `task is 'x', expected 'y'`, `weights checksum mismatch`, ...).
- `inspect_artifact(dir, expected_task=...)`, `list_artifacts(root, task=...)`,
  `require_valid(dir, task=...)` (raises `ArtifactError`). Records carry task, name, version,
  base model, dataset version, metrics, expected and actual sha256, weights file and size,
  created_at, git sha, `model_key` (`<name>@<version>`).
- CLI: `uv run python -m devasya_ml.registry list [--task T] [--json] [--no-verify]` and
  `uv run python -m devasya_ml.registry verify <dir> [--task T]` (exit code 1 if invalid).

The checksum covers the primary weights file only. Tokenizer and config files are not hashed;
a changed tokenizer would not be detected.

## Versioning

- Semantic versions; artifacts are immutable. Every training entrypoint refuses to write into
  an existing `<task>/<version>` directory: bump `version` in the config to retrain.
- `model_key` = `<name>@<version>` identifies a fine-tuned model everywhere (API logs, stored
  vectors, `kg_page_state` model version). Base hub models keep `<hub name>@<revision[:12]>`.
- Embedding vectors are stored per `model_key` (`block_embeddings.model_key`), so vectors of
  the base and the fine-tuned model never mix. Switching `EMBEDDING_ARTIFACT_DIR` requires
  re-indexing (`make index-rebuild WORKSPACE=...`); until then semantic search has no vectors
  for the new key.

## Lineage

Each artifact records:

- `base_model`: hub name and pinned revision (`BAAI/bge-small-en-v1.5@5c38ec7c...`), or
  `none (trained from scratch ...)` for GraphSAGE.
- `dataset_version`: `1.0.0-train` (workspace-eval TRAIN split), `content-types-1.0.0`, or
  `graph-export-<sha256[:12]>` of the export file.
- `git_sha` of the training run, `created_at`, validation metrics, and `train_config.json`.
- The training report (`ml/evaluation/reports/<kind>-<UTC>-<sha7>/`) has the dataset hash,
  environment (hardware, torch version, dirty flag) and per-epoch history; evaluation reports
  reference the artifact by `model_key` and weights sha256.

## API adapters and fallback

Settings (in `core/config.py`): `RERANKER_ARTIFACT_DIR`, `EMBEDDING_ARTIFACT_DIR`,
`CLASSIFIER_ARTIFACT_DIR`, `CLASSIFIER_DEVICE`, `MODEL_REGISTRY_DIR`.

| adapter                                 | unset              | valid artifact                                                                                                                     | missing / invalid artifact                                                                          |
| --------------------------------------- | ------------------ | ---------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| `knowledge.providers.build_reranker`    | base Cross-Encoder | loads the artifact directory; `model_key` `<name>@<version>`                                                                       | warning `model artifact rejected; using the base model` (task, directory name, problem), base model |
| `knowledge.providers.build_embedder`    | base Bi-Encoder    | loads the artifact; `model_key` `<name>@<version>`, `model_revision` = version; 384 dimensions checked at load and on every vector | warning, base model                                                                                 |
| `knowledge.classifier.build_classifier` | `None`             | `LocalContentClassifier` (`version` = `<name>@<version>`)                                                                          | warning, `None` (callers skip classification)                                                       |

- Verification happens when the provider is built (hashlib only); weights load lazily on the
  first call or at worker start-up (`load()`), in a worker thread.
- The classifier rejects artifacts whose `labels.json` differs from the eight contract labels.
  `classify(texts)` takes at most 64 texts, truncates each to 4,000 characters, runs the model
  via `asyncio.to_thread` behind a semaphore (`EMBEDDING_MAX_CONCURRENCY`), and checks that
  every prediction has a known label and a finite confidence. There is no heuristic fallback:
  without a valid artifact there is no classifier.
- `ContentTypeClassifier.load()` verifies the checksum again (defence in depth) and requires
  the state dict to match the architecture.
- Logs never contain paths, weights or text; only the task, the artifact directory name, the
  model key and the problem class.

## Known gaps

- `Settings.embedding_model_key` still returns the base model key when an embedding artifact
  is configured; code paths use `embedder.model_key`, which is correct.
- The API evaluation CLI (`devasya_api.evaluation reranker --finetuned`) builds its own
  reranker from the directory and reports it as `artifact:reranking/<v>` with revision
  `000000000000`; it does not go through the registry check.
- `MODEL_REGISTRY_DIR` is not read by the ML code; the `/responsible-ai/models` route can pass
  it to `devasya_ml.registry.list_artifacts`.
