"""Claim checkers: lexical default, NLI Cross-Encoder (when cached locally), fallback."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from devasya_api.core.config import Settings
from devasya_api.safety.grounding import (
    LexicalChecker,
    NLIChecker,
    acheck_claims,
    build_claim_checker,
    check_claims,
    split_claims,
)

NLI_MODEL = "cross-encoder/nli-deberta-v3-xsmall"
EVIDENCE = {"S1": "The quarterly budget review is scheduled for March in Berlin."}


def _settings(**update: object) -> Settings:
    return Settings(_env_file=None, app_env="test").model_copy(update=update)


def _nli_cached() -> bool:
    cache = Path.home() / ".cache" / "huggingface" / "hub"
    folder = cache / f"models--{NLI_MODEL.replace('/', '--')}" / "snapshots"
    return folder.is_dir() and any(folder.glob("*/model.safetensors"))


def test_default_checker_is_lexical() -> None:
    assert isinstance(build_claim_checker(_settings()), LexicalChecker)


def test_nli_load_failure_falls_back_to_lexical(caplog: pytest.LogCaptureFixture) -> None:
    settings = _settings(safety_claim_checker="nli", safety_nli_model="/nonexistent/model")
    with caplog.at_level(logging.WARNING, logger="devasya_api.safety.grounding"):
        checker = build_claim_checker(settings)
    assert isinstance(checker, LexicalChecker)
    assert any("NLI claim checker unavailable" in r.message for r in caplog.records)


def test_unloaded_nli_checker_refuses_to_score() -> None:
    with pytest.raises(RuntimeError):
        NLIChecker(NLI_MODEL).support("x y", ["x y"])


def test_split_claims_and_invalid_refs() -> None:
    claims = split_claims("The review is in March [S1]. It happens in Berlin [S1, S7].")
    assert [c.refs for c in claims] == [["S1"], ["S1", "S7"]]
    report = check_claims("The review is in March [S1]. It happens in Berlin [S7].", EVIDENCE)
    assert report.invalid_refs == 1
    assert report.uncited == 1


async def test_async_check_runs_in_thread() -> None:
    report = await acheck_claims("The budget review is scheduled for March [S1].", EVIDENCE)
    assert report.unsupported == 0


@pytest.mark.skipif(not _nli_cached(), reason=f"{NLI_MODEL} not in the local HF cache")
def test_nli_checker_separates_entailed_contradicted_and_unrelated() -> None:
    checker = build_claim_checker(_settings(safety_claim_checker="nli"))
    assert isinstance(checker, NLIChecker)
    assert checker.method.startswith("nli:")
    passage = [EVIDENCE["S1"]]
    entailed = checker.support("The budget review takes place in March.", passage)
    contradicted = checker.support("The budget review takes place in June.", passage)
    unrelated = checker.support("The office has a new gym.", passage)
    assert entailed >= checker.threshold
    assert contradicted < checker.threshold
    assert unrelated < checker.threshold
    probs = checker.probabilities("The budget review takes place in June.", passage)
    assert probs[0]["contradiction"] > 0.5
    # The lexical checker cannot tell the contradiction apart (shared words): NLI can.
    report = check_claims("The budget review takes place in June [S1].", EVIDENCE, checker)
    assert report.unsupported == 1
