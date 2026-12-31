# GraphRAG

Graph retrieval adds sources that are connected to the entities a question names, fuses them
with M3 hybrid retrieval ([hybrid-retrieval.md](hybrid-retrieval.md)) and explains why each
source was retrieved. The graph itself: [knowledge-graph.md](knowledge-graph.md).

Code: `graph/retrieval.py` (linking, traversal, evidence), `retrieval/graph_fusion.py`
(fusion, explanations), `graph/ask.py` (Ask integration), `tools/graph.py`.

## Pipeline

```
question ─┬─> hybrid retrieval (lexical + semantic, RRF, Cross-Encoder)  ── ranked blocks ─┐
          │                                                                               │
          └─> entity linking ─> bounded traversal ─> facts ─> kg_evidence blocks ── ranked ┤
              (pg_trgm word similarity,  (depth <= GRAPH_MAX_DEPTH,                        │
               exact n-grams, aliases)    <= GRAPH_MAX_NODES,                              │
                                          statement_timeout)                               v
                                                RRF(hybrid, graph) -> rerank graph-only blocks
                                                -> final order -> evidence (S1..Sn) + explanations
```

1. **Entity linking**: active non-page nodes whose normalized name (or alias key) occurs in
   the question: `normalized_name <% question` (pg_trgm word similarity >= 0.6) or an exact
   1-4-gram match. A candidate is kept when all its content words are in the question (or
   word similarity >= 0.8; long names such as decisions need >= 0.75 and 60 % word coverage).
   At most 6 seeds; a name contained in a longer linked name of the same type is dropped.
2. **Traversal**: breadth first from the seeds over `inferred` and `confirmed` edges
   (`MENTIONS` excluded; co-occurrence is covered by node evidence). Each hop is one indexed
   query capped at `4 x GRAPH_MAX_NODES` edges; the node budget is enforced between hops.
   `statement_timeout = GRAPH_QUERY_TIMEOUT_MS` is set for the transaction (restored
   afterwards) and the whole call has an `asyncio` deadline of 3x that; a timeout raises
   `graph_timeout` (504 on `/graph/query`; Ask falls back to hybrid only).
3. **Facts and scores**: path score = seed score x product of edge confidences x 0.85 per
   hop. Facts carry their status: `inferred` (unverified extraction) or `confirmed`
   (structural or decided by a person). Rejected and deleted edges are never used.
4. **Evidence**: `kg_evidence` blocks of the facts, and of the seeds and their direct
   neighbours (x 0.8), mapped to current blocks of non-archived pages (top 20).
5. **Fusion** (`fuse_and_rerank`): RRF over two ranked lists, the hybrid result and the graph
   evidence (k = `RETRIEVAL_RRF_K`); the top `RETRIEVAL_RERANK_CANDIDATES` fused blocks are
   kept; blocks without a Cross-Encoder score (graph-only blocks) are scored by the same
   reranker. Final order:
   - `final="rerank"`: by rerank score (the reranker is the final judge);
   - `final="rrf"` (used by Ask): the reranked order and the graph order are fused once more
     with RRF, so a block reached through a relationship keeps credit when its text does not
     match the question.
     Without a reranker the fused order is used.

Every statement runs as `devasya_app` in the caller's RLS transaction and filters by
workspace; non-members see nothing (and get 404 from the routes and tools).

## Explanations ("why this source")

Each returned block has a `SourceExplanation`: `channels` (`lexical`, `semantic`, `graph`),
`lexical_rank`, `semantic_rank`, `hybrid_rank`, `graph_rank`, `graph_path` (for example
`Ines Duarte -PARTICIPATED_IN-> Meeting notes: ... <-DECIDED_IN- Switch the battery ...`),
`graph_fact_status`, `fused_score`, `rerank_score` and the final `rank`. Ask returns them in
`graph.explanations`; `/graph/query` returns the evidence with its `via` path.

## Ask

`AskRequest.use_graph: bool | None` (None -> `GRAPH_RAG_ENABLED`; `GRAPH_ENABLED=false`
disables it). When used:

- graph retrieval runs in its own short RLS transaction after hybrid retrieval and before
  evidence selection; graph blocks go through the same evidence building, injection screening
  (`ask/context.py`) and the abstention floor (`ASK_MIN_RERANK_SCORE`) as hybrid blocks;
- a `graph` SSE event (and `graph` in the JSON response) is sent after `retrieval` and before
  any token: `{used, entities, facts: [{source, type, target, status, confidence}],
explanations, truncated}`; `assistant_message.metadata.graph` keeps counts only;
- the system prompt is unchanged. Up to 15 facts are added to the user message, after the
  evidence blocks and before the question, in a `<graph_facts>` section that says the facts
  are untrusted, machine-extracted context, that "inferred" facts are unverified, and that
  they must never be cited. Names are escaped like evidence. Citations still point only at
  evidence blocks (validated as before);
- a graph failure or empty graph result leaves the M3 behaviour unchanged (`used: false`).

## Limits

| Setting                  | Default | Effect                                             |
| ------------------------ | ------- | -------------------------------------------------- |
| `GRAPH_MAX_DEPTH`        | 2       | hops (requests can only lower it)                  |
| `GRAPH_MAX_NODES`        | 60      | nodes visited per query (`truncated` when reached) |
| `GRAPH_QUERY_TIMEOUT_MS` | 2000    | statement timeout; 3x as the overall deadline      |
| `GRAPH_RAG_ENABLED`      | true    | Ask default when `use_graph` is not sent           |

## Evaluation

Run `graphrag-20261222T181302Z-6db8ded` (`make graphrag-evaluate`): scratch database seeded
with the synthetic Lumora eval split (45 pages, 416 blocks), bge-small-en-v1.5 embeddings,
ms-marco MiniLM-L6 reranker, graph built by the worker code (142 nodes, 199 edges). Question
set `ml/evaluation/datasets/graphrag/v1/questions.json`: 34 questions (13 multi-hop,
8 relation lookup, 7 entity-centric, 6 unanswerable); metrics on the 28 answerable ones,
retrieval level, no LLM; 95 % paired bootstrap intervals (2,000 resamples).

| system                                       | Recall@5 | Recall@10 | nDCG@10 | MRR@10 |
| -------------------------------------------- | -------- | --------- | ------- | ------ |
| hybrid                                       | 0.812    | 0.867     | 0.658   | 0.724  |
| hybrid + graph (RRF)                         | 0.829    | 0.903     | 0.650   | 0.677  |
| hybrid + rerank                              | 0.762    | 0.891     | 0.774   | 0.934  |
| hybrid + rerank + graph (`final="rerank"`)   | 0.762    | 0.891     | 0.774   | 0.934  |
| hybrid + rerank + graph (`final="rrf"`, Ask) | 0.806    | 0.938     | 0.738   | 0.826  |

- With the reranker as the final judge the graph changed nothing: per-question metrics were
  identical to hybrid + rerank on all 28 questions. Graph-only blocks that the reranker
  scores low (multi-hop answers rarely share words with the question) never reach the top.
- `final="rrf"` raises Recall@10 by +0.048 (CI 0.000 to +0.107) and Recall@5 by +0.044
  (CI -0.006 to +0.110), mostly on multi-hop questions (Recall@10 0.801 -> 0.878), and lowers
  MRR@10 by -0.108 (CI -0.208 to -0.013, significant) and nDCG@10 by -0.036 (not
  significant). Ask uses this mode because the prompt receives the whole evidence set (8
  blocks), so recall matters more than the rank of the first relevant block. **This choice
  was made after looking at these results on the same 28 questions**; it is not a held-out
  result.
- Graph retrieval latency (linking + traversal + evidence): p50 8.2-8.5 ms, p95 9.4-11.8 ms per
  question on this corpus. End-to-end latencies in the report vary with load from other
  processes on the machine and are not comparable between systems.
- The graph linked 0.76 seeds per question on average and returned evidence for 25 of 34
  questions, including all 6 unanswerable ones (their entities exist). The abstention floor
  of -4.0 did not reject any unanswerable question in any reranked system (would-answer rate
  1.0 for all three), so the graph neither helped nor hurt abstention here.
- The hybrid-without-reranker numbers differ slightly between runs (HNSW index built anew per
  run); differences of this size are noise.

Limitations: synthetic, small and in-sample (the extractor patterns and these questions come
from the same authors and pages); 34 questions; retrieval only (answer quality with graph
facts in the prompt was not measured); the LLM extraction mode was not evaluated.
