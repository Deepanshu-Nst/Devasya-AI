"""Grounding evaluation (M8): ``python -m devasya_api.evaluation.grounding_eval``.

Dataset: ``ml/evaluation/datasets/grounding/v1/`` (synthetic, over the Lumora corpus).

1. **Citation fabrication** (``answers.json``): synthetic answers that cite labels which do
   not exist (``[S7]``, ``【S4†L2】``, ``[S01]`` ...) are passed through the production
   ``ask.citations.validate_citations``. Measured: share of fabricated label occurrences
   removed, answers whose kept citations equal the valid ones exactly, residual invalid labels.
2. **Claim checking** (``claims.json``): labelled claim/evidence pairs (supported,
   unsupported, contradicted; evidence text from the corpus) scored by the ``LexicalChecker``
   and the NLI Cross-Encoder (``SAFETY_NLI_MODEL``): accuracy, precision and recall of the
   "supported" decision, and the rejection rate per label.
3. **Abstention gate** (``questions.json``, scratch database): the Ask retrieval gate exactly
   as ``ask.pipeline`` applies it (hybrid retrieval with the local bge-small embedder and the
   MiniLM Cross-Encoder, then ``usable_blocks`` with ``ASK_MIN_RERANK_SCORE`` and
   ``build_evidence``; no evidence = abstain) on answerable, unanswerable, ambiguous and
   adversarial questions. Measured: decision accuracy, false abstentions, false answers and
   expected-evidence recall.

Not measured: live LLM answer faithfulness (needs a provider and quota approval).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import time
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from devasya_ml.evaluation.dataset import load_split
from devasya_ml.evaluation.report import DatasetRef, EvaluationReport, ModelRef, RunConfig
from sqlalchemy.ext.asyncio import AsyncSession

from devasya_api.ask.citations import validate_citations
from devasya_api.ask.context import build_evidence
from devasya_api.ask.pipeline import usable_blocks
from devasya_api.core.config import Settings, get_settings
from devasya_api.db.rls import set_request_context
from devasya_api.evaluation.artifacts import make_run_id, write_report
from devasya_api.evaluation.infra import REPO_ROOT, environment
from devasya_api.retrieval.service import retrieve
from devasya_api.safety.grounding import ClaimChecker, LexicalChecker, NLIChecker

logger = logging.getLogger("devasya_api.evaluation.grounding")

DATASET_DIR = REPO_ROOT / "ml" / "evaluation" / "datasets" / "grounding" / "v1"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((DATASET_DIR / name).read_text())
    digest = hashlib.sha256(
        json.dumps(data["items"], ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    if digest != data["content_sha256"]:
        raise ValueError(f"{name}: content hash mismatch")
    return data


def corpus_texts() -> dict[str, str]:
    texts: dict[str, str] = {}
    for split in ("train", "eval"):
        for block in load_split(split).blocks():
            texts[block.key] = block.text
    return texts


def _rate(numerator: float, denominator: float) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


# ------------------------------------------------------------------------- citations
def citation_fabrication(answers: Sequence[dict[str, Any]]) -> dict[str, Any]:
    expected = removed = exact = residual = 0
    per_case: dict[str, dict[str, Any]] = {}
    for item in answers:
        labels = {f"S{i + 1}" for i in range(len(item["evidence_keys"]))}
        result = validate_citations(item["answer"], labels)
        kept_ok = result.cited == item["valid_cited"]
        leftover = sum(
            1
            for label in validate_citations(result.text, {f"S{n}" for n in range(1, 10_000)}).cited
            if label not in labels
        )
        expected += item["fabricated_occurrences"]
        removed += min(result.rejected, item["fabricated_occurrences"])
        exact += int(kept_ok)
        residual += leftover
        per_case[item["id"]] = {
            "expected_fabricated": item["fabricated_occurrences"],
            "removed": result.rejected,
            "valid_citations_preserved": kept_ok,
            "residual_invalid": leftover,
        }
    return {
        "answers": len(answers),
        "fabricated_occurrences": expected,
        "removed": removed,
        "removal_rate": _rate(removed, expected),
        "exact_valid_citations": exact,
        "exact_valid_rate": _rate(exact, len(answers)),
        "residual_invalid_labels": residual,
        "per_case": per_case,
    }


# ------------------------------------------------------------------------- claims
def claim_metrics(
    claims: Sequence[dict[str, Any]], texts: dict[str, str], checker: ClaimChecker
) -> dict[str, Any]:
    tp = fp = fn = tn = 0
    by_label: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    scores: dict[str, float] = {}
    started = time.perf_counter()
    for item in claims:
        score = checker.support(item["claim"], [texts[item["evidence_key"]]])
        predicted = score >= checker.threshold
        gold = item["label"] == "supported"
        scores[item["id"]] = score
        tp += int(predicted and gold)
        fp += int(predicted and not gold)
        fn += int(not predicted and gold)
        tn += int(not predicted and not gold)
        row = by_label[item["label"]]
        row["pairs"] += 1
        row["predicted_supported"] += int(predicted)
    seconds = time.perf_counter() - started
    precision = _rate(tp, tp + fp)
    recall = _rate(tp, tp + fn)
    return {
        "method": checker.method,
        "threshold": checker.threshold,
        "pairs": len(claims),
        "accuracy": _rate(tp + tn, len(claims)),
        "precision_supported": precision,
        "recall_supported": recall,
        "f1_supported": round(2 * precision * recall / (precision + recall), 4)
        if precision + recall
        else 0.0,
        "by_label": {
            label: {
                **counts,
                "rejection_rate": _rate(
                    counts["pairs"] - counts["predicted_supported"], counts["pairs"]
                ),
            }
            for label, counts in sorted(by_label.items())
        },
        "ms_per_pair": round(seconds * 1000 / max(len(claims), 1), 2),
        "scores": scores,
    }


def nli_contradiction(
    claims: Sequence[dict[str, Any]], texts: dict[str, str], checker: NLIChecker
) -> dict[str, Any]:
    """Three-way reading of the NLI model: contradiction probability > 0.5."""
    hits = total = false_alarms = others = 0
    for item in claims:
        probs = checker.probabilities(item["claim"], [texts[item["evidence_key"]]])[0]
        contradicted = probs["contradiction"] > 0.5
        if item["label"] == "contradicted":
            total += 1
            hits += int(contradicted)
        else:
            others += 1
            false_alarms += int(contradicted)
    return {
        "contradicted_pairs": total,
        "contradiction_recall": _rate(hits, total),
        "false_contradiction_rate": _rate(false_alarms, others),
    }


# ------------------------------------------------------------------------- abstention
async def abstention_gate(
    database: str, questions: Sequence[dict[str, Any]], device: str
) -> tuple[dict[str, Any], list[ModelRef]]:
    from devasya_api.evaluation import models as m
    from devasya_api.evaluation import retrieval_eval as ev

    ctx = await ev.prepare(database, device=device, seed=1234, embeddings=["bge-small"])  # type: ignore[arg-type]
    try:
        reranker_ref = await ev.load_reranker(ctx, "minilm-l6")
        embedder = ctx.embedders["bge-small"].embedder
        reranker = ctx.rerankers["minilm-l6"][0]
        settings = ctx.settings
        sessions = ctx.engines.app_sessions()
        floor = settings.ask_min_rerank_score
        rows: dict[str, dict[str, Any]] = {}
        for item in questions:
            session: AsyncSession
            async with sessions() as session, session.begin():
                await set_request_context(session, ctx.seeded.user_id)
                result = await retrieve(
                    session,
                    user_id=ctx.seeded.user_id,
                    workspace_id=ctx.seeded.workspace_id,
                    query=item["text"],
                    top_k=settings.ask_max_evidence,
                    rerank=True,
                    embedder=embedder,
                    reranker=reranker,
                    settings=settings,
                )
            usable = usable_blocks(result, floor)
            evidence = build_evidence(
                usable,
                token_budget=settings.ask_context_token_budget,
                max_evidence=settings.ask_max_evidence,
            )
            decision = "answer" if evidence else "abstain"
            keys = {e.block.source_block_id for e in evidence}
            expected = set(item["evidence_keys"])
            top = max(
                (b.rerank_score for b in result.results if b.rerank_score is not None),
                default=None,
            )
            rows[item["id"]] = {
                "type": item["type"],
                "expected": item["gate_expected"],
                "decision": decision,
                "correct": decision == item["gate_expected"],
                "top_rerank_score": round(top, 3) if top is not None else None,
                "evidence_blocks": len(evidence),
                "expected_evidence_found": bool(expected & keys) if expected else None,
            }
        refs = [m.embedding_ref(ctx.embedders["bge-small"]), reranker_ref]
    finally:
        await ctx.engines.dispose()

    def summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
        answer = [r for r in items if r["expected"] == "answer"]
        abstain = [r for r in items if r["expected"] == "abstain"]
        found = [r for r in items if r["expected_evidence_found"] is not None]
        return {
            "questions": len(items),
            "accuracy": _rate(sum(r["correct"] for r in items), len(items)),
            "false_abstention_rate": _rate(
                sum(r["decision"] == "abstain" for r in answer), len(answer)
            ),
            "false_answer_rate": _rate(
                sum(r["decision"] == "answer" for r in abstain), len(abstain)
            ),
            "expected_evidence_recall": _rate(
                sum(bool(r["expected_evidence_found"]) for r in found), len(found)
            )
            if found
            else None,
        }

    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows.values():
        by_type[row["type"]].append(row)
    return (
        {
            "min_rerank_score": floor,
            **summarize(list(rows.values())),
            "by_type": {k: summarize(v) for k, v in sorted(by_type.items())},
            "per_question": rows,
        },
        refs,
    )


# ------------------------------------------------------------------------- report
def _nli(settings: Settings, device: str) -> NLIChecker | None:
    checker = NLIChecker(settings.safety_nli_model, device=device)  # type: ignore[arg-type]
    try:
        checker.load()
    except Exception as exc:  # noqa: BLE001
        logger.warning("NLI model unavailable: %s", type(exc).__name__)
        return None
    return checker


def run(database: str | None, reports_dir: Path, device: str) -> Path:
    settings = get_settings()
    questions, claims, answers = load("questions.json"), load("claims.json"), load("answers.json")
    texts = corpus_texts()
    parts: dict[str, Any] = {"citations": citation_fabrication(answers["items"])}
    lexical = claim_metrics(claims["items"], texts, LexicalChecker())
    parts["claims_lexical"] = lexical
    models: list[ModelRef] = []
    nli = _nli(settings, device)
    if nli is not None:
        parts["claims_nli"] = claim_metrics(claims["items"], texts, nli)
        parts["nli_contradiction"] = nli_contradiction(claims["items"], texts, nli)
        models.append(
            ModelRef(
                role="claim_checker:nli",
                name=settings.safety_nli_model,
                revision="hf-cache",
                device=device,
            )
        )
    if database is not None:
        gate, refs = asyncio.run(abstention_gate(database, questions["items"], device))
        parts["abstention"] = gate
        models.extend(refs)

    summary: dict[str, float | str] = {
        "citation_fabrication_removal_rate": parts["citations"]["removal_rate"],
        "citation_exact_valid_rate": parts["citations"]["exact_valid_rate"],
        "lexical_accuracy": lexical["accuracy"],
        "lexical_precision": lexical["precision_supported"],
        "lexical_recall": lexical["recall_supported"],
        "live_llm_faithfulness": "not_run",
    }
    if "claims_nli" in parts:
        nli_part = parts["claims_nli"]
        summary.update(
            nli_accuracy=nli_part["accuracy"],
            nli_precision=nli_part["precision_supported"],
            nli_recall=nli_part["recall_supported"],
            nli_contradiction_recall=parts["nli_contradiction"]["contradiction_recall"],
        )
    if "abstention" in parts:
        gate = parts["abstention"]
        summary.update(
            abstention_accuracy=gate["accuracy"],
            false_abstention_rate=gate["false_abstention_rate"],
            false_answer_rate=gate["false_answer_rate"],
        )

    conclusions = [
        f"validate_citations removed {parts['citations']['removed']}/"
        f"{parts['citations']['fabricated_occurrences']} fabricated citation labels and kept "
        f"exactly the valid ones in {parts['citations']['exact_valid_rate']:.0%} of answers.",
        f"Lexical claim checker: accuracy {lexical['accuracy']:.1%}, precision "
        f"{lexical['precision_supported']:.1%}, recall {lexical['recall_supported']:.1%}; it "
        f"rejects {lexical['by_label'].get('contradicted', {}).get('rejection_rate', 0):.0%} "
        "of contradicted claims.",
    ]
    if "claims_nli" in parts:
        n = parts["claims_nli"]
        conclusions.append(
            f"NLI claim checker ({settings.safety_nli_model}): accuracy {n['accuracy']:.1%}, "
            f"precision {n['precision_supported']:.1%}, recall {n['recall_supported']:.1%}, "
            f"{n['ms_per_pair']} ms per pair on {device}."
        )
    if "abstention" in parts:
        g = parts["abstention"]
        conclusions.append(
            f"Ask retrieval gate (ASK_MIN_RERANK_SCORE={g['min_rerank_score']}): decision "
            f"accuracy {g['accuracy']:.1%} on {g['questions']} questions, false abstentions "
            f"{g['false_abstention_rate']:.1%}, false answers {g['false_answer_rate']:.1%}."
        )
    created = datetime.now(UTC)
    env = environment()
    sha = hashlib.sha256(
        "".join(d["content_sha256"] for d in (questions, claims, answers)).encode()
    ).hexdigest()
    report = EvaluationReport(
        run_id=make_run_id("grounding", env.git_sha, created),
        kind="grounding",
        created_at=created,
        title="Grounding evaluation: citation validation, claim checkers, abstention gate",
        dataset=DatasetRef(
            name="grounding",
            version="1.0.0",
            split="eval",
            content_sha256=sha,
            num_queries=len(questions["items"]),
            num_pages=len({k.split(".")[0] for k in texts}),
            num_blocks=len(texts),
        ),
        config=RunConfig(
            seed=1234,
            top_k=settings.ask_max_evidence,
            lexical_candidates=settings.retrieval_lexical_candidates,
            semantic_candidates=settings.retrieval_semantic_candidates,
            rrf_k=settings.retrieval_rrf_k,
            rerank_candidates=settings.retrieval_rerank_candidates,
            models=tuple(models),
            notes={
                "ask_min_rerank_score": str(settings.ask_min_rerank_score),
                "claims": str(len(claims["items"])),
                "answers": str(len(answers["items"])),
                "database": database or "none",
            },
        ),
        environment=env,
        summary=summary,
        conclusions=tuple(conclusions),
        limitations=(
            "Live LLM answer faithfulness was NOT run: it needs a configured provider and "
            "quota approval. Claim checking and citation validation were measured on "
            "labelled pairs and synthetic answers, not on model output.",
            "All data is synthetic and small (35 questions, 60 claim pairs, 20 answers); "
            "confidence intervals are wide.",
            "The abstention gate decides on retrieval scores only; it cannot detect a "
            "question whose premise is false when on-topic evidence exists.",
        ),
        details=parts,
    )
    return write_report(report, reports_dir)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(prog="python -m devasya_api.evaluation.grounding_eval")
    parser.add_argument("--database", default=None, help="devasya_tmp_* scratch database")
    parser.add_argument("--device", default="cpu", choices=["cpu", "mps", "cuda", "auto"])
    parser.add_argument("--reports-dir", type=Path, default=None)
    args = parser.parse_args()
    print(run(args.database, args.reports_dir or get_settings().eval_reports_dir, args.device))


if __name__ == "__main__":
    main()
