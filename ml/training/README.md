# ml/training

**Responsibility:** shared training entrypoints (seeding, logging, artifact writing). Kept separate from evaluation.
**Inputs:** a `DatasetVersion` and a task config.
**Outputs:** a `ModelArtifact` with weights hash, git SHA and metrics, written to the git-ignored registry.
**Metrics:** training loss and the task metrics reported by `ml/evaluation`.
**Milestone:** M6. Scaffolding only. Install with the `train` extra.
