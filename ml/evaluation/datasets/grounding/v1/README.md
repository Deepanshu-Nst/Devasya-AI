# grounding v1.0.0 (synthetic)

Grounding cases over the fictional Lumora corpus (`workspace-eval@1.0.0`), used by
`make grounding-evaluate`.

* `questions.json`: 35 questions (15 answerable, 8 unanswerable, 6 ambiguous, 6
  adversarial) with the expected Ask retrieval-gate decision (`answer` / `abstain`) and the
  block keys that should be retrieved.
* `claims.json`: 60 claim/evidence pairs labelled `supported` (26), `contradicted` (23) or
  `unsupported` (11); evidence is a corpus block key.
* `answers.json`: 20 synthetic answers with fabricated citation labels (ASCII, CJK and
  full-width brackets, out-of-range and malformed labels) and the expected valid citations.

Each file carries `content_sha256` over its `items`. All text is invented; no real data.
