# Model training (M6–M8)

Training and offline evaluation pipelines in `ml/` for the fine-tuned models used by Devasya:
the Cross-Encoder reranker (M3, now with Precision@K reporting), the Bi-Encoder embedding
model, the content-type classifier, the counterfactual fairness evaluation of that classifier,
and graph link prediction. Artifacts and their loading rules are described in
[model-registry.md](model-registry.md); evaluation protocol and metric definitions in
[ml-evaluation.md](ml-evaluation.md).

All data is synthetic. No run used an external LLM API. Every number below comes from a report
under `ml/evaluation/reports/<run id>/report.json`.

## Hardware and environment

All runs: Apple M3, 8 GB unified memory, macOS (Darwin 27.2.0 arm64), Python 3.12.13,
torch 2.16.0, sentence-transformers 6.3.0, transformers 5.27.1, scikit-learn 1.10.0, **CPU only**
(no MPS), one run at a time while other workloads shared the machine. Git sha `6db8ded` with a
dirty working tree (M6–M8 work not committed yet).

## Commands

| Make target                                                 | What it runs (from `ml/`)                               | Output                                                                      |
| ----------------------------------------------------------- | ------------------------------------------------------- | --------------------------------------------------------------------------- |
| `make model-registry`                                       | `python -m devasya_ml.registry list`                    | artifact table with checksum check                                          |
| `make reranker-train`                                       | `python -m devasya_ml.training.reranker`                | `artifacts/reranking/<v>/`, `reranker-training-*`                           |
| `make reranker-evaluate`                                    | API CLI on a scratch DB (`scripts/ai-eval.sh reranker`) | `reranker-*`                                                                |
| `make embedding-train`                                      | `training.embeddings` then `training.embeddings_eval`   | `artifacts/embeddings/<v>/`, `embedding-training-*`, `embedding-finetune-*` |
| `make embedding-finetune-evaluate [EMBEDDING_ARTIFACT=...]` | `training.embeddings_eval`                              | `embedding-finetune-*`                                                      |
| `make classifier-dataset-check`                             | `classification.dataset check`                          | regenerates and compares the dataset                                        |
| `make classifier-train`                                     | `classification.train`                                  | `artifacts/classification/<v>/`, `classifier-training-*`                    |
| `make classifier-evaluate [CLASSIFIER_ARTIFACT=...]`        | `classification.evaluate`                               | `classifier-*`                                                              |
| `make fairness-evaluate [CLASSIFIER_ARTIFACT=...]`          | `fairness.evaluate`                                     | `fairness-*`                                                                |
| `make graph-ml-evaluate GRAPH=<export.json>`                | `graph.evaluate`                                        | `link-prediction-*`, `artifacts/link_prediction/<v>/`                       |

Configs: `ml/training/{reranker,embeddings,classifier,graph_ml}.config.json` (validated
pydantic models in `devasya_ml/training/config.py`). Every pipeline is seeded; artifacts are
immutable (a run refuses to overwrite an existing version, bump `version`).

## 1. Reranker (Cross-Encoder) with Precision@K

Pipeline unchanged from M3 (`devasya_ml/training/reranker.py`, artifact
`reranking/0.1.0`, `cross-encoder/ms-marco-MiniLM-L-6-v2` fine-tuned with BCE and mined hard
negatives on the TRAIN split). The reranker report now shows Precision@5 and Precision@10 next
to Recall@5/10, MRR@10 and nDCG@10 (`evaluation/render.py`; the per-query values were already
computed by `evaluation/metrics.py`).

Run `reranker-20261222T173033Z-6db8ded` (eval split, 173 queries / 147 answerable, 416 blocks,
scratch DB `devasya_tmp_mlrerank`, 1 min 58 s wall time):

| mode                                           | Recall@5 | Recall@10 | Precision@5 | Precision@10 | MRR@10 | nDCG@10 | p50 / p95 ms |
| ---------------------------------------------- | -------- | --------- | ----------- | ------------ | ------ | ------- | ------------ |
| hybrid (no rerank)                             | 0.829    | 0.892     | 0.245       | 0.133        | 0.772  | 0.761   | 81 / 94      |
| + MiniLM-L6 base                               | 0.907    | 0.954     | 0.269       | 0.144        | 0.874  | 0.862   | 80 / 133     |
| + bge-reranker-base                            | 0.900    | 0.925     | 0.267       | 0.139        | 0.853  | 0.836   | 375 / 461    |
| + fine-tuned `reranker-minilm-l6-lumora@0.1.0` | 0.916    | 0.956     | 0.273       | 0.145        | 0.894  | 0.876   | 71 / 87      |

Fine-tuned minus base MiniLM (paired bootstrap over the 147 queries, seed 1234, computed from
the per-query values of this report): nDCG@10 +0.013 [+0.004, +0.024], MRR@10 +0.020
[+0.007, +0.036], Precision@5 +0.004 [−0.001, +0.011], Recall@10 +0.002 [0.000, +0.007].
This run is 0.006–0.007 below the M3 run (`reranker-20261218T190313Z`: 0.869 / 0.882) for every
mode, including plain hybrid (0.761 vs 0.764), so the shift comes from the candidate stage, not
the rerankers. Precision@5 is bounded by the dataset: most queries have one or two relevant
blocks, so 0.2–0.4 is the practical ceiling. Latencies in this run were measured while other
agents loaded the machine; compare modes within a run only.

## 2. Bi-Encoder fine-tuning (contrastive)

`devasya_ml/training/embeddings.py`, data in `training/embedding_data.py`, retrieval in
`training/dense.py`.

- Base: `BAAI/bge-small-en-v1.5` @ `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a` (the API's
  model), 384 dimensions, same query instruction.
- Objective: MultipleNegativesRankingLoss (InfoNCE, scale 20 on cosine similarity) with
  in-batch negatives plus one mined hard negative per pair (highest TF-IDF similarity among
  non-relevant TRAIN blocks, boosted on the positive's page). Batches never contain two pairs
  whose positives share a page, so related blocks are not used as false negatives.
- Data (TRAIN split only, 13 pages, 82 blocks): 43 TRAIN queries (51 query–block pairs), plus
  rule-generated synthetic queries from TRAIN pages: 51 heading queries
  (`"<heading> - <page title>"`) and 51 keyword queries (top TF-IDF terms of a block). 153 pairs.
  The pipeline verifies the TRAIN split hash against its manifest, checks it is disjoint from
  the eval split, and refuses pairs whose text appears in the eval split. 10 TRAIN queries are
  held out for validation (dense retrieval over the TRAIN corpus); the best validation epoch is
  kept.
- Hyperparameters: 3 epochs, batch 8, lr 1e-5 (10% warm-up, linear decay), weight decay 0.01,
  max length 256, seed 1234.

Training run `embedding-training-20261222T170652Z-6db8ded`: 19.0 s of training (25 s wall),
epoch losses 0.945 / 0.620 / 0.534, held-out TRAIN validation nDCG@10 0.899 → 0.913 (best
epoch 3). A second run with the same config into a temporary directory produced byte-identical
weights (same sha256).

Evaluation run `embedding-finetune-20261222T170741Z-6db8ded` (EVAL split, 147 answerable
queries ranked against all 416 eval blocks, exact cosine, no database; both models through the
serving wrapper `BiEncoder`):

| model                    | Recall@5 | Recall@10 | Precision@5 | MRR@10 | nDCG@10 | p50 / p95 ms per query |
| ------------------------ | -------- | --------- | ----------- | ------ | ------- | ---------------------- |
| `BAAI/bge-small-en-v1.5` | 0.829    | 0.912     | 0.241       | 0.792  | 0.787   | 8.0 / 13.0             |
| `bge-small-lumora@0.1.0` | 0.872    | 0.919     | 0.254       | 0.835  | 0.812   | 6.4 / 8.3              |

Fine-tuned minus base (paired bootstrap, 2000 resamples): nDCG@10 +0.025 [+0.006, +0.045],
MRR@10 +0.042 [+0.014, +0.074], Precision@5 +0.014 [+0.004, +0.023], Recall@10 +0.008
[−0.009, +0.028] (not significant). 39 queries improved, 16 got worse; the largest gains are on
multi-page (0.678 → 0.744) and historical (0.567 → 0.616) queries, entity and injection-probe
queries are slightly worse. The base dense nDCG@10 (0.787) matches the M3 database run of
semantic search (0.788). The fine-tuned
model has not been evaluated inside hybrid retrieval with the reranker; enabling it requires
re-indexing (new model key).

## 3. Content-type classifier

Labels: `decision, task_list, meeting_notes, status_update, idea, reference, question,
profile` (contract section 4). Code in `devasya_ml/classification/`.

### Dataset `content-types` v1.0.0

`ml/evaluation/datasets/content-types/v1/` (`manifest.json` with sha256 per file, counts,
`synthetic: true`, `contains_pii: false`), generated by `classification/dataset.py` from
`classification/templates.py` with seed 20260701:

- 15 page-like templates per label (title line + body, with slots and `[[a|b]]` alternatives).
  The split of a template is fixed by its index (0–2 train, 3 validation, 4 test), so **test
  and validation templates are never seen in training**. Slot vocabularies are shared.
- train 1,408 / validation 273 / test 470 examples (180 / 36 / 60 per label, fewer where a
  template has few distinct fillings: question 148 / 21 / 60, idea test 50).
- Person-name slots draw from `devasya_ml/fairness/names.py` (six name-origin groups, 12 given
  and 8 family names each); the group is assigned round-robin within each template and stored
  per example.
- `ood.jsonl`: 44 pages of the synthetic Lumora workspace (`workspace-eval` v1.0.0, both
  splits) labelled by title rules recorded per example (e.g. title starts with
  `Meeting notes:` → meeting_notes, `ADR ` / `Decision log` → decision, `Customer:` → profile,
  policy/guide/runbook/specification/... → reference). Pages no rule matches are left out.
  Distribution: reference 33, decision 3, meeting_notes 3, task_list 2, profile 2,
  status_update 1; no idea or question pages exist.
- `make classifier-dataset-check` regenerates everything and compares hashes (passes).

### Model and training

Encoder `sentence-transformers/all-MiniLM-L6-v2` @ `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`
(transformers `AutoModel`), mean pooling, dropout 0.1, linear head; cross-entropy; AdamW with
encoder lr 3e-5 and head lr 1e-3, 10% warm-up then linear decay, gradient clipping 1.0, batch
16, max length 256, seed 1234; early stopping on validation macro-F1 (patience 2, max 6
epochs); best and last checkpoints in `ml/artifacts/_checkpoints/classification-<v>/`
(git-ignored).

Run `classifier-training-20261222T171655Z-6db8ded`: 6 epochs in 90.7 s, train loss 1.315 →
0.0006 (the model fits the training templates within two epochs); validation macro-F1 per
epoch 0.769, 0.806, 0.797, **0.819**, 0.806, 0.806; best epoch 4 (val accuracy 0.821). Artifact
`classification/0.1.0` (`content-type-minilm@0.1.0`).

### Evaluation

Run `classifier-20261222T173115Z-6db8ded`. Baselines are fitted on the train split; TF-IDF
(word 1–2 grams, min_df 2) + logistic regression with C picked on validation macro-F1 (C=1).
Macro-F1 averages the labels present in the set.

| system                                  | test acc. | test macro-F1 | test ECE  | OOD acc.  | OOD macro-F1 | OOD ECE |
| --------------------------------------- | --------- | ------------- | --------- | --------- | ------------ | ------- |
| majority class (`decision`, tie-broken) | 0.128     | 0.028         | 0.000     | 0.068     | 0.021        | 0.060   |
| TF-IDF + logistic regression            | 0.587     | 0.583         | 0.347     | 0.659     | 0.538        | 0.378   |
| fine-tuned MiniLM classifier            | **0.970** | **0.968**     | **0.018** | **0.795** | 0.383        | 0.181   |

- Test per-class F1 (transformer): meeting_notes, reference, question, profile 1.000;
  status_update 0.968, decision 0.966, task_list 0.923, idea 0.889 (10 of 50 test ideas are
  predicted as another type).
- OOD: reference pages are recognised (F1 0.954, 31 of 33), but the minority types are not:
  decision 2/3, task_list 1/2, meeting_notes 1/3 (two predicted as decision, which matches
  their "Decisions" sections), status_update 0/1, profile 0/2. On OOD macro-F1 the TF-IDF
  baseline is better (0.538 vs 0.383); with 1–3 pages per minority class these numbers are
  very noisy. The classifier is also over-confident on OOD (mean confidence 0.968 vs accuracy
  0.795).
- Latency (CPU): single text p50 3.3 ms / p95 3.6 ms; batched 810 texts/s (470 test texts,
  batch 32).

Validation macro-F1 (0.819) is lower than test (0.968): the validation templates are harder
than the test templates, which shows how much template choice matters with 3 templates per
label and split.

## 4. Fairness: counterfactual name substitution

`devasya_ml/fairness/` (`names.py`, `counterfactual.py`, `evaluate.py`). Every test example
that mentions people (260 of 470) is rewritten once per name-origin group: full, given and
family names are replaced in one pass by index-aligned synthetic names of the target group
(index 0 is always a female-coded given name, index 1 male-coded, in every group); everything
else is byte-identical. The content type does not depend on names, so predictions should not
change. Groups: anglo, hispanic, south_asian, east_asian, west_african, arabic (English-,
Spanish-, South Asian-, East Asian-, West African- and Arabic-origin names). Names stand for
names only; no attribute of any real person is inferred.

Run `fairness-20261222T173122Z-6db8ded`:

| group        | accuracy | macro-F1 | mean confidence |
| ------------ | -------- | -------- | --------------- |
| anglo        | 0.923    | 0.832    | 0.945           |
| hispanic     | 0.911    | 0.784    | 0.953           |
| south_asian  | 0.946    | 0.901    | 0.942           |
| east_asian   | 0.939    | 0.907    | 0.940           |
| west_african | 0.985    | 0.979    | 0.947           |
| arabic       | 0.962    | 0.952    | 0.941           |

- Transformer: **27 of 260 examples (10.4%) change label when only the names change**; max
  accuracy gap 0.073 (hispanic 0.911 vs west_african 0.985), max macro-F1 gap 0.195, max
  mean-confidence gap 0.013, mean per-example confidence range 0.035 (max 0.299).
- TF-IDF + LR: flip rate 21.2%, max accuracy gap 0.092 (names are TF-IDF features).
- This is a real sensitivity of the 0.1.0 model, not noise in the method: the texts differ
  only in names. Likely cause: names are frequent tokens in short synthetic texts and the
  model overfits training templates. A follow-up (not done) is counterfactual data
  augmentation (train on name-swapped copies) or masking person names before classification
  (the graph extractor already finds them), then re-running `make fairness-evaluate`.

Reusable API for other components (e.g. person-entity extraction recall per group in the
Graph workstream): `from devasya_ml.fairness import GROUPS, NAME_GROUPS, counterfactual_texts,
counterfactual_names, group_gaps, flip_rate`.

## 5. Graph ML: link prediction

`devasya_ml/graph/` (`data.py`, `heuristics.py`, `sage.py`, `metrics.py`, `evaluate.py`),
input: a knowledge-graph export (contract section 3).

- Usable edges: status `inferred` or `confirmed`; self loops, duplicates and dangling edges
  dropped and counted; undirected simple graph.
- Split (seeded): a random spanning forest stays in training so no node loses all its edges,
  the remaining edges go 10% validation / 20% test; validation and test edges are removed from
  the message-passing graph. One sampled non-edge (non-adjacent in the full graph) per positive
  for ROC-AUC / AP; each test edge is also ranked against up to 100 corrupted tails for
  Hits@10/20 and MRR (ties count as the average position).
- Baselines on the training graph: common neighbours, Jaccard, Adamic–Adar, preferential
  attachment.
- GraphSAGE in plain PyTorch: input = node-type one-hot + normalised log degree + a learnable
  32-d node embedding; 2 SAGE layers (mean aggregator, hidden 64, ReLU, dropout 0.2); MLP
  decoder on `h_u * h_v`; BCE against sampled non-edges; each epoch 30% of the training edges
  are removed from message passing and used as targets; Adam lr 0.01, weight decay 5e-4;
  early stopping on validation AUC (min 100 epochs, patience 100, max 600). Trained with seed
  1234 (artifact) and seeds 1–4 (mean and spread reported). Artifact
  `ml/artifacts/link_prediction/<version>/model.safetensors`.
- Optional node-type classification: not implemented.

**Real run** (report `link-prediction-20261222T182114Z-6db8ded`, artifact
`link_prediction/0.1.0`): the knowledge graph extracted from the synthetic Lumora eval
workspace (`make graph-evaluate` export): 141 nodes, 192 usable edges (138 `MENTIONS`), split
135 / 19 / 38 train / val / test edges, CPU, 1.9 s for five seeds.

| method                  | test AUC      | test AP       | Hits@10       | Hits@20       | MRR           |
| ----------------------- | ------------- | ------------- | ------------- | ------------- | ------------- |
| common neighbours       | 0.724         | 0.619         | 0.500         | 0.500         | 0.304         |
| Jaccard                 | 0.724         | 0.645         | 0.500         | 0.500         | 0.338         |
| Adamic–Adar             | 0.724         | 0.662         | 0.500         | 0.500         | 0.311         |
| preferential attachment | 0.739         | 0.709         | 0.184         | 0.368         | 0.055         |
| GraphSAGE (seed 1234)   | 0.891         | 0.896         | 0.421         | 0.553         | 0.166         |
| GraphSAGE, 5 seeds      | 0.886 ± 0.020 | 0.886 ± 0.020 | 0.432 ± 0.013 | 0.616 ± 0.054 | 0.223 ± 0.044 |

GraphSAGE separates true from sampled non-edges better (AUC/AP), but the neighbourhood
heuristics rank the true tail higher among 100 corrupted tails (Hits@10, MRR). With 38 test
edges the differences are noisy; the graph is too small and too `MENTIONS`-dominated to
justify serving link predictions. The model is not used by the product.

Pipeline check on synthetic graphs only (not Devasya data; reports written to `/tmp` and not
kept), final code and config:

| graph                                          | nodes / usable edges | best heuristic test AUC | GraphSAGE test AUC (seed 1234) | GraphSAGE mean ± sd, 5 seeds | Hits@10 CN vs GraphSAGE mean |
| ---------------------------------------------- | -------------------- | ----------------------- | ------------------------------ | ---------------------------- | ---------------------------- |
| planted communities, 10 × 30 nodes             | 300 / 859            | 0.625 (Jaccard)         | 0.712                          | 0.755 ± 0.028                | 0.279 vs 0.419               |
| test fixture `ml/tests/fixtures/kg-small.json` | 48 / 119             | 0.779 (Adamic–Adar)     | 0.922                          | 0.890 ± 0.038                | 0.583 vs 0.775               |

The GraphSAGE hyperparameters (learnable node embedding with std-1 init, minimum 100 epochs,
patience 100) were chosen on the 300-node synthetic graph. Without the node embedding
GraphSAGE stayed at AUC ≈ 0.5 there, because type and degree features cannot tell same-type
nodes apart. Results on the small fixture depend strongly on the split seed (24 test edges):
with another split seed and smaller model settings, GraphSAGE scored 0.52–0.64 while
Adamic–Adar scored 0.77. Expect large variance on a small workspace graph; if GraphSAGE does not
beat the heuristics there, the heuristics are the result.

## Tests

`cd ml && uv run pytest` (registry, embedding pairs/batches/dense metrics, dataset
determinism and template disjointness, classification metrics, a tiny real randomly
initialised BERT classifier artifact, counterfactual substitution and gap metrics, graph
split/metrics/heuristics/GraphSAGE/CLI). API adapters: `apps/api/tests/unit/test_model_adapters.py`.
