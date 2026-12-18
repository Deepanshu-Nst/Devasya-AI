# ml/evaluation

**Responsibility:** offline evaluation harness, independent of training code.
**Inputs:** a model artifact and a frozen, versioned eval dataset. Eval datasets never change once published; create a new version instead.
**Outputs:** metric reports tied to artifact version and dataset version.
**Metrics:** retrieval recall@k, MRR, nDCG; classifier F1; ASR WER.
**Milestone:** M3 for retrieval metrics, M6 for the rest. Scaffolding only.
