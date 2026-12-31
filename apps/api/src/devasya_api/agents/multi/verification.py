"""Deterministic verification of a drafted answer (the verification agent's checks).

Checks, all against what tools actually retrieved (the run's evidence list):

* citation validity: every ``[S#]`` label exists (fabricated labels are problems); cited
  blocks that no longer exist (``get_citations``) are problems;
* claim support: each sentence that cites evidence is scored against the cited passages by
  ``safety.grounding.check_claims`` (lexical by default, NLI when configured);
* fact references of research/knowledge outputs that pointed at unknown labels (removed
  earlier by the runtime) are reported.

Verdict: ``pass`` without draft problems; ``revise`` while revision rounds remain; else
``fail``, and the final answer drops the sentences that remain unsupported. Scores are
signals from text overlap or entailment models, not proof that an answer is true.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from devasya_api.agents.multi.messages import VerificationReport
from devasya_api.ask.citations import validate_citations
from devasya_api.core.config import Settings
from devasya_api.safety import grounding
from devasya_api.safety.grounding import ClaimChecker, LexicalChecker, check_claims

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")
_MARK = re.compile(r"\[\s*(S\d{1,4}(?:\s*[,;]\s*S\d{1,4})*)\s*\]")
_LABEL = re.compile(r"S\d{1,4}")
REMOVED_NOTE = (
    "(Verification could not confirm {n} statement(s) against the cited evidence; "
    "they were removed.)"
)


_CHECKERS: dict[tuple[str, str, str], ClaimChecker] = {}


def build_checker(settings: Settings) -> ClaimChecker:
    """The configured claim checker (``SAFETY_CLAIM_CHECKER``); lexical when the NLI
    builder is unavailable or fails to load. Cached per process and configuration so a run
    never reloads the NLI model."""
    key = (settings.safety_claim_checker, settings.safety_nli_model, settings.safety_nli_device)
    cached = _CHECKERS.get(key)
    if cached is not None:
        return cached
    checker = _build_checker(settings)
    _CHECKERS[key] = checker
    return checker


def _build_checker(settings: Settings) -> ClaimChecker:
    builder = getattr(grounding, "build_claim_checker", None)
    if builder is not None:
        try:
            checker: ClaimChecker = builder(settings)
        except Exception:  # noqa: BLE001 - verification must not fail on a model load
            return LexicalChecker()
        return checker
    return LexicalChecker()


def cited_labels(text: str) -> list[str]:
    out: list[str] = []
    for m in _MARK.finditer(text):
        for label in _LABEL.findall(m.group(1)):
            if label not in out:
                out.append(label)
    return out


@dataclass(frozen=True, slots=True)
class VerificationOutcome:
    report: VerificationReport
    text: str  # draft with invalid labels removed (and unsupported sentences on ``fail``)
    cited: list[str]
    feedback: list[str]


def verify_draft(
    draft: str,
    evidence: Sequence[Mapping[str, Any]],
    *,
    round_: int,
    max_rounds: int,
    checker: ClaimChecker | None = None,
    unavailable_refs: Collection[str] = (),
    fact_problems: Sequence[str] = (),
) -> VerificationOutcome:
    checker = checker or LexicalChecker()
    passages = {str(e["ref"]): str(e.get("excerpt", "")) for e in evidence}
    labels = cited_labels(draft)
    invalid = [label for label in labels if label not in passages]
    report = check_claims(draft, passages, checker)
    unsupported = [c.text[:300] for c in report.claims if c.cited_refs and not c.supported]
    unavailable = [r for r in labels if r in unavailable_refs]
    feedback = [
        *(f"label [{r}] does not exist in the evidence" for r in invalid),
        *(f"[{r}] points to a block that no longer exists" for r in unavailable),
        *(f"not supported by the cited evidence: {c}" for c in unsupported),
    ]
    problems = [
        *(f"fabricated citation {r}" for r in invalid),
        *(f"unavailable source {r}" for r in unavailable),
        *fact_problems,
    ]
    cited_claims = [c for c in report.claims if c.cited_refs]
    support = (
        sum(1 for c in cited_claims if c.supported) / len(cited_claims) if cited_claims else 1.0
    )
    confidence = support * (0.8 if problems else 1.0)
    if not evidence:
        confidence = min(confidence, 0.5)
    if not feedback:
        verdict = "pass"
    elif round_ < max_rounds:
        verdict = "revise"
    else:
        verdict = "fail"
    valid = set(passages) - set(unavailable_refs)
    validated = validate_citations(draft, valid)
    text = validated.text
    if verdict == "fail" and unsupported:
        text, removed = drop_unsupported(text, passages, checker)
        if removed:
            text = f"{text}\n\n{REMOVED_NOTE.format(n=removed)}".strip()
        validated = validate_citations(text, valid)
        text = validated.text
    return VerificationOutcome(
        VerificationReport(
            verdict=verdict,
            unsupported_claims=unsupported,
            citation_problems=problems,
            confidence=round(max(0.0, min(1.0, confidence)), 3),
            checked_claims=len(report.claims),
            round=round_,
            method=getattr(checker, "method", "lexical"),
        ),
        text,
        validated.cited,
        feedback,
    )


def drop_unsupported(
    text: str, passages: Mapping[str, str], checker: ClaimChecker
) -> tuple[str, int]:
    """Remove sentences with a cited claim the checker does not support."""
    kept: list[str] = []
    removed = 0
    for paragraph in text.split("\n"):
        sentences = _SENTENCE.split(paragraph) if paragraph.strip() else [paragraph]
        keep_sentences = []
        for sentence in sentences:
            claims = check_claims(sentence, passages, checker).claims
            if any(c.cited_refs and not c.supported for c in claims):
                removed += 1
                continue
            keep_sentences.append(sentence)
        kept.append(" ".join(keep_sentences))
    return "\n".join(kept).strip(), removed
