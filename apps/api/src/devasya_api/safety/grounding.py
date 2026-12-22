"""Claim-level grounding checks for generated answers (used by verification and evals).

``split_claims`` splits an answer into sentence claims with their ``[S#]`` markers.
``check_claims`` scores each claim against the text of the evidence it cites (or all
evidence when it cites nothing) with a ``ClaimChecker``. The default ``LexicalChecker`` is
deterministic content-word coverage. ``build_claim_checker(settings)`` returns it, or with
``SAFETY_CLAIM_CHECKER=nli`` an ``NLIChecker``: a local NLI Cross-Encoder
(``SAFETY_NLI_MODEL``, default ``cross-encoder/nli-deberta-v3-xsmall``) whose score is the
entailment probability of the claim given the best passage. If the model cannot be loaded,
a warning is logged and the lexical checker is used. Model inference is CPU/GPU bound:
async callers use :func:`acheck_claims`, which runs the check in a worker thread.

A score is a signal derived from observable text overlap or model entailment scores, not a
proof that the answer is true.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:
    from devasya_api.core.config import Settings

logger = logging.getLogger("devasya_api.safety.grounding")

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")
_MARK = re.compile(r"\[\s*(S\d{1,4}(?:\s*[,;]\s*S\d{1,4})*)\s*\]")
_LABEL = re.compile(r"S\d{1,4}")
_WORD = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)?")
_STOP_WORDS = (
    "a an the and or but of to in on at for by with from as is are was were be been being "
    "it its this that these those there their they them he she his her we our you your i "
    "not no do does did has have had will would can could should may might must than then "
    "so such which who whom what when where why how all any each also only into about over "
    "under"
)
_STOP = frozenset(_STOP_WORDS.split(" "))


@dataclass(frozen=True, slots=True)
class Claim:
    text: str
    refs: list[str]


@dataclass(frozen=True, slots=True)
class ClaimCheck:
    text: str
    cited_refs: list[str]
    supported: bool
    score: float
    method: str
    missing_refs: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class GroundingReport:
    claims: list[ClaimCheck]
    unsupported: int
    uncited: int
    invalid_refs: int

    @property
    def supported_ratio(self) -> float:
        return 1.0 if not self.claims else 1 - self.unsupported / len(self.claims)


class ClaimChecker(Protocol):
    method: str
    threshold: float

    def support(self, claim: str, passages: Sequence[str]) -> float: ...


def _content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1}


class LexicalChecker:
    """Fraction of the claim's content words (numbers weigh double) found in the passages."""

    method = "lexical-v1"

    def __init__(self, threshold: float = 0.6) -> None:
        self.threshold = threshold

    def support(self, claim: str, passages: Sequence[str]) -> float:
        words = _content_words(claim)
        if not words:
            return 1.0
        found = set().union(*(_content_words(p) for p in passages)) if passages else set()
        weight = {w: 2.0 if any(c.isdigit() for c in w) else 1.0 for w in words}
        total = sum(weight.values())
        return round(sum(weight[w] for w in words if w in found) / total, 3)


def split_claims(answer: str) -> list[Claim]:
    claims: list[Claim] = []
    for raw in _SENTENCE.split(answer.strip()):
        refs: list[str] = []
        for m in _MARK.finditer(raw):
            for label in _LABEL.findall(m.group(1)):
                if label not in refs:
                    refs.append(label)
        text = _MARK.sub("", raw).strip()
        if len(_content_words(text)) >= 2:
            claims.append(Claim(text, refs))
    return claims


def check_claims(
    answer: str, evidence: Mapping[str, str], checker: ClaimChecker | None = None
) -> GroundingReport:
    """Check every claim of ``answer`` against ``evidence`` (label -> passage text)."""
    checker = checker or LexicalChecker()
    checks: list[ClaimCheck] = []
    invalid = 0
    uncited = 0
    for claim in split_claims(answer):
        missing = [r for r in claim.refs if r not in evidence]
        invalid += len(missing)
        valid = [r for r in claim.refs if r in evidence]
        if not valid:
            uncited += 1
        passages = [evidence[r] for r in valid] if valid else list(evidence.values())
        score = checker.support(claim.text, passages)
        checks.append(
            ClaimCheck(
                claim.text, valid, score >= checker.threshold, score, checker.method, missing
            )
        )
    return GroundingReport(checks, sum(1 for c in checks if not c.supported), uncited, invalid)


async def acheck_claims(
    answer: str, evidence: Mapping[str, str], checker: ClaimChecker | None = None
) -> GroundingReport:
    """:func:`check_claims` in a worker thread (model inference must not block the loop)."""
    return await asyncio.to_thread(check_claims, answer, evidence, checker)


# ------------------------------------------------------------------------------ NLI checker
NLI_MAX_PASSAGE_CHARS = 2000


class NLIChecker:
    """Entailment probability from a local NLI Cross-Encoder (premise: passage).

    The score of a claim is the highest entailment probability over its passages. The model
    is loaded by :meth:`load` (``build_claim_checker`` does that) and is thread safe for
    inference. Labels are read from the model config (``id2label``), never assumed.
    """

    def __init__(
        self,
        model_name: str,
        *,
        device: Literal["auto", "cpu", "mps", "cuda"] = "cpu",
        threshold: float = 0.5,
    ) -> None:
        self.model_name = model_name
        self.device = device
        self.threshold = threshold
        self.method = f"nli:{model_name.rsplit('/', 1)[-1]}"[:64]
        self._model: Any = None
        self._entail = 1
        self._contra = 0
        self._lock = threading.Lock()

    def load(self) -> None:
        from devasya_ml._device import resolve_device
        from sentence_transformers import CrossEncoder

        device = resolve_device(self.device)
        model = CrossEncoder(self.model_name, device=device, max_length=512)
        labels = {str(v).lower(): int(k) for k, v in model.config.id2label.items()}
        if "entailment" not in labels:
            raise RuntimeError("model has no entailment label")
        self._entail = labels["entailment"]
        self._contra = labels.get("contradiction", -1)
        self._model = model

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def probabilities(self, claim: str, passages: Sequence[str]) -> list[dict[str, float]]:
        """``[{entailment, contradiction}]`` per passage."""
        if self._model is None:
            raise RuntimeError("NLI model not loaded")
        if not passages:
            return []
        pairs = [(p[:NLI_MAX_PASSAGE_CHARS], claim) for p in passages]
        with self._lock:
            probs = self._model.predict(pairs, apply_softmax=True, show_progress_bar=False)
        out: list[dict[str, float]] = []
        for row in probs:
            values = [float(x) for x in row]
            out.append(
                {
                    "entailment": values[self._entail],
                    "contradiction": values[self._contra] if self._contra >= 0 else 0.0,
                }
            )
        return out

    def support(self, claim: str, passages: Sequence[str]) -> float:
        probs = self.probabilities(claim, passages)
        return round(max((p["entailment"] for p in probs), default=0.0), 3)


def build_claim_checker(settings: Settings) -> ClaimChecker:
    """``LexicalChecker`` (default) or a loaded ``NLIChecker`` (``SAFETY_CLAIM_CHECKER=nli``).

    Loading the NLI model can take seconds: call this once at startup, not per request. Any
    failure (extra not installed, model not downloadable, bad config) logs a warning and
    returns the lexical checker, so verification never silently reports model scores that
    were not computed.
    """
    if settings.safety_claim_checker != "nli":
        return LexicalChecker()
    checker = NLIChecker(settings.safety_nli_model, device=settings.safety_nli_device)
    try:
        checker.load()
    except Exception as exc:  # noqa: BLE001 - any load failure falls back
        logger.warning(
            "NLI claim checker unavailable, using lexical checker",
            extra={"error_type": type(exc).__name__},
        )
        return LexicalChecker()
    return checker
