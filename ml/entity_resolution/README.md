# ml/entity_resolution

**Responsibility:** decide when two mentions (people, projects, pages) refer to the same entity.
**Inputs:** versioned mention pairs with match labels, no PII.
**Outputs:** `ModelArtifact` (task `entity_resolution`).
**Metrics:** pairwise precision/recall/F1, cluster purity.
**Milestone:** M6. Scaffolding only.
