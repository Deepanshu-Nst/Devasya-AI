# ml/auto_filing

**Responsibility:** classifier that proposes where a captured item should be filed. Baseline: LightGBM; then a transformer.
**Inputs:** versioned labelled items (text features, candidate destinations) without PII.
**Outputs:** `ModelArtifact` (task `auto_filing`) plus calibration data. Low-confidence predictions must abstain.
**Metrics:** macro/micro F1, top-k accuracy, abstention rate vs precision.
**Milestone:** M6 (feature itself ships in M4). Scaffolding only.
