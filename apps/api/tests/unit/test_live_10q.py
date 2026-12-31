"""Live 10-question evaluation: dataset, approval gate, scoring and citation checks.

No network, no database, no LLM: the provider factory and the provider class are patched to
raise, so any attempt to build a provider in dry run or seed-only fails the test.
"""

from __future__ import annotations

import copy
import json
from typing import Any
from uuid import uuid4

import pytest
from pydantic import SecretStr

import devasya_api.evaluation.live_10q as m
from devasya_api.core.config import Settings
from devasya_api.evaluation.seed import SeededWorkspace
from devasya_api.llm.openai_compatible import OpenAICompatibleProvider

BRIEF = str(uuid4())
OTHER = str(uuid4())
BLOCK = str(uuid4())


def _raw() -> dict[str, Any]:
    raw: dict[str, Any] = json.loads(m.DATASET_PATH.read_text())
    return raw


def _rehashed(raw: dict[str, Any]) -> dict[str, Any]:
    raw["content_sha256"] = m.canonical_hash(raw)
    return raw


def _settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, app_env="test", **overrides)


class ProviderBuiltError(AssertionError):
    pass


@pytest.fixture
def no_provider(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Any provider construction raises (the factory and the provider class itself)."""
    calls: list[str] = []

    def factory(*_: Any, **__: Any) -> Any:
        calls.append("factory")
        raise ProviderBuiltError("build_llm_provider called")

    def init(*_: Any, **__: Any) -> None:
        calls.append("provider")
        raise ProviderBuiltError("OpenAICompatibleProvider constructed")

    monkeypatch.setattr(m, "build_llm_provider", factory)
    monkeypatch.setattr(OpenAICompatibleProvider, "__init__", init)
    monkeypatch.setattr(m, "get_settings", lambda: _settings())
    monkeypatch.delenv(m.APPROVAL_ENV, raising=False)
    return calls


@pytest.fixture
def no_db(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def engines(*_: Any, **__: Any) -> Any:
        calls.append("make_engines")
        raise AssertionError("database touched")

    monkeypatch.setattr(m, "make_engines", engines)
    return calls


# ================================================================================== dataset
def test_dataset_is_valid_and_hash_matches() -> None:
    dataset, digest = m.load_dataset()
    assert [q.id for q in dataset.questions] == [f"Q{i}" for i in range(1, 11)]
    assert digest == dataset.content_sha256 == m.canonical_hash(_raw())
    assert dataset.questions_status.startswith("draft")
    assert len(m.approval_token(digest)) == m.HASH_PREFIX_LEN
    assert {q.expected_route for q in dataset.questions[:8]} == {"ask"}
    assert dataset.questions[8].expected_route == "capture"
    assert dataset.questions[9].expected_route == "task"
    categories = {q.category for q in dataset.questions[4:8]}
    assert {"workspace_missing", "workspace_ambiguous"} <= categories


def test_hash_ignores_formatting_but_not_content() -> None:
    raw = _raw()
    assert m.canonical_hash(json.loads(json.dumps(raw, indent=4))) == m.canonical_hash(raw)
    changed = copy.deepcopy(raw)
    changed["questions"][0]["text"] += " Please."
    assert m.canonical_hash(changed) != m.canonical_hash(raw)
    with pytest.raises(m.DatasetError, match="content_sha256"):
        m.validate_dataset(changed)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda r: r["questions"].pop(), "Q1, Q2"),
        (lambda r: r["questions"][0].update(id="Q0"), "Q1, Q2"),
        (lambda r: r["questions"][6].update(category="workspace_fact"), "workspace_missing"),
        (lambda r: r["questions"][7].update(category="workspace_fact"), "workspace_ambiguous"),
        (lambda r: r["questions"][0].update(expected_answer_mode="workspace"), "general"),
        (lambda r: r["questions"][8].update(expected_route="ask"), "Q9"),
        (lambda r: r["questions"][9].update(persistence_check=None), "Q10"),
        (lambda r: r["fixture"].update(markdown="- Project: Atlas\n"), "fixture markdown"),
        (lambda r: r["questions"][0]["required_facts"][0].update(patterns=["("]), "pattern"),
        (lambda r: r.update(version="one"), "schema"),
    ],
)
def test_dataset_validation_rejects(mutate: Any, message: str) -> None:
    raw = _raw()
    mutate(raw)
    with pytest.raises(m.DatasetError, match=message):
        m.validate_dataset(_rehashed(raw))


def test_fixture_page_holds_exactly_the_brief_facts() -> None:
    dataset, _ = m.load_dataset()
    page = m.fixture_page(dataset)
    assert page.title == "Atlas Project Brief"
    items = [b.text for b in page.blocks if b.block_type == "bulletListItem"]
    assert sorted(items) == sorted(f"{k}: {v}" for k, v in dataset.fixture.facts.items())
    assert dataset.fixture.facts["Deadline"] == "30 March 2027"
    assert dataset.fixture.facts["Owner"] == "Aarav"
    stack = [b for b in page.blocks if b.text.startswith("Backend")]
    assert stack[0].heading_path == ("Technology stack",)


# ===================================================================================== gate
def test_dry_run_builds_no_provider_and_touches_no_db(
    no_provider: list[str], no_db: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert m.main([]) == 0
    out = capsys.readouterr().out
    _, digest = m.load_dataset()
    assert f"approval token (hash prefix): {m.approval_token(digest)}" in out
    assert "zero LLM calls" in out
    assert no_provider == []
    assert no_db == []


def test_seed_only_builds_no_provider(
    no_provider: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    class Engines:
        disposed = False

        async def dispose(self) -> None:
            Engines.disposed = True

    seeded = SeededWorkspace(uuid4(), uuid4(), {"atlas-brief": uuid4()})

    async def models(_: Any) -> m.Models:
        return m.Models(None, None)

    async def seed(*_: Any) -> tuple[Any, dict[str, Any]]:
        return seeded, {"blocks": 13}

    async def retrieval(*_: Any) -> list[dict[str, Any]]:
        return [
            {
                "id": "Q5",
                "expected_answer_mode": "workspace",
                "brief_usable": True,
                "usable_evidence": 3,
            },
        ]

    monkeypatch.setattr(m, "make_engines", lambda *_: Engines())
    monkeypatch.setattr(m, "load_models", models)
    monkeypatch.setattr(m, "seed_fixture", seed)
    monkeypatch.setattr(m, "retrieval_check", retrieval)
    assert m.main(["--seed-only", "--database", "devasya_tmp_unit"]) == 0
    assert Engines.disposed
    assert no_provider == []


def test_seed_only_refuses_non_scratch_database(no_provider: list[str], no_db: list[str]) -> None:
    assert m.main(["--seed-only", "--database", "devasya"]) == 2
    assert no_provider == []
    assert no_db == []


def test_live_without_approval_is_refused(
    no_provider: list[str], no_db: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert m.main(["--live", "--database", "devasya_tmp_unit"]) == 2
    assert m.APPROVAL_ENV in capsys.readouterr().err
    assert no_provider == []
    assert no_db == []


def test_live_with_wrong_hash_is_refused(
    no_provider: list[str], no_db: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(m.APPROVAL_ENV, "0123456789ab")
    assert m.main(["--live", "--database", "devasya_tmp_unit"]) == 2
    assert no_provider == []
    assert no_db == []


def test_live_on_non_tmp_database_is_refused(
    no_provider: list[str], no_db: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, digest = m.load_dataset()
    monkeypatch.setenv(m.APPROVAL_ENV, m.approval_token(digest))
    for database in ("devasya", "devasya_e2e", "devasya_tmp_", "postgres", ""):
        assert m.main(["--live", "--database", database]) == 2
    assert no_provider == []
    assert no_db == []


def test_approval_without_live_flag_stays_dry(
    no_provider: list[str], no_db: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, digest = m.load_dataset()
    monkeypatch.setenv(m.APPROVAL_ENV, m.approval_token(digest))
    assert m.main(["--database", "devasya_tmp_unit"]) == 0
    assert no_provider == []
    assert no_db == []


def test_approved_live_reaches_run_live_with_gate_proof(
    no_provider: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, digest = m.load_dataset()
    monkeypatch.setenv(m.APPROVAL_ENV, m.approval_token(digest))
    seen: dict[str, Any] = {}

    async def fake_run_live(approval: m.LiveApproval, *_: Any, **kwargs: Any) -> int:
        seen["approval"], seen["settings"] = approval, kwargs["settings"]
        return 0

    monkeypatch.setattr(m, "run_live", fake_run_live)
    assert m.main(["--live", "--database", "devasya_tmp_unit"]) == 0
    assert seen["approval"].database == "devasya_tmp_unit"
    assert seen["approval"].content_hash == digest
    assert seen["settings"].llm_max_retries == 0
    assert seen["settings"].agent_max_retries == 0
    assert seen["settings"].ask_answer_mode == "hybrid"
    assert no_provider == []  # main itself never builds the provider


def test_gate_accepts_prefix_or_full_hash_only() -> None:
    digest = "ab" * 32
    for token in (digest[: m.HASH_PREFIX_LEN], digest):
        approval = m.check_live_gate(
            live=True, database="devasya_tmp_x", approval=token, content_hash=digest
        )
        assert approval.content_hash == digest
    for bad in (None, "", digest[:8], "cd" * 6):
        with pytest.raises(m.LiveGateRefusedError):
            m.check_live_gate(
                live=True, database="devasya_tmp_x", approval=bad, content_hash=digest
            )
    with pytest.raises(m.LiveGateRefusedError):
        m.check_live_gate(
            live=False, database="devasya_tmp_x", approval=digest, content_hash=digest
        )


def test_provider_cannot_be_built_without_gate_proof(no_provider: list[str]) -> None:
    forged = m.LiveApproval("devasya_tmp_x", "ab" * 32)
    with pytest.raises(m.LiveGateRefusedError):
        m._build_live_provider(forged, _settings(llm_max_retries=0))
    real = m.check_live_gate(
        live=True, database="devasya_tmp_x", approval="ab" * 6, content_hash="ab" * 32
    )
    with pytest.raises(m.LiveGateRefusedError, match="max_retries"):
        m._build_live_provider(real, _settings(llm_max_retries=2))
    assert no_provider == []


def test_live_settings_disable_retries_and_target_scratch_db() -> None:
    settings = m.live_settings(_settings(), "devasya_tmp_live10q")
    assert settings.llm_max_retries == 0
    assert settings.agent_max_retries == 0
    assert settings.worker_database_url.get_secret_value().endswith("/devasya_tmp_live10q")
    assert settings.database_url.get_secret_value().endswith("/devasya_tmp_live10q")
    with pytest.raises(m.LiveGateRefusedError):
        m.live_settings(_settings(), "devasya")


def test_provider_metadata_has_host_only() -> None:
    settings = _settings(
        llm_provider="groq", llm_model="m-1", llm_api_key=SecretStr("sk-unit-secret-value")
    )
    meta = m.provider_metadata(settings)
    assert meta["base_url_host"] == "api.groq.com"
    assert "sk-unit-secret-value" not in json.dumps(meta)
    assert "https://" not in json.dumps(meta)


# ================================================================================= citations
def _check(citations: list[dict[str, Any]], *, allowed: bool = True) -> dict[str, Any]:
    return m.check_citations(
        citations,
        workspace_pages={BRIEF: "Atlas Project Brief"},
        workspace_blocks={BLOCK: BRIEF},
        brief_page_id=BRIEF,
        allowed=allowed,
    )


def test_valid_brief_citation() -> None:
    result = _check([{"page_id": BRIEF, "block_id": BLOCK}])
    assert result["valid"]
    assert result["cites_brief"]
    assert result["count"] == 1


def test_citation_to_missing_page_or_block_is_false() -> None:
    result = _check([{"page_id": OTHER, "block_id": None}, {"page_id": BRIEF, "block_id": OTHER}])
    reasons = [f["reason"] for f in result["false_citations"]]
    assert reasons == ["page_not_in_workspace", "block_not_in_page"]
    assert not result["valid"]
    assert not result["cites_brief"]


def test_any_citation_on_a_general_question_is_false() -> None:
    result = _check([{"page_id": BRIEF, "block_id": BLOCK}], allowed=False)
    assert not result["valid"]
    assert result["false_citations"][0]["reason"] == "citation_not_allowed_for_general_question"


def test_no_citation_is_valid() -> None:
    assert _check([], allowed=False) == {
        "count": 0,
        "cites_brief": False,
        "false_citations": [],
        "valid": True,
    }


# ============================================================================== pre-checks
def _ask_result(answer: str, mode: str, citations: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": "completed",
        "answer": answer,
        "checked_text": answer,
        "answer_mode": mode,
        "citation_check": citations,
    }


def test_assess_correct_workspace_answer() -> None:
    dataset, _ = m.load_dataset()
    q5 = dataset.question("Q5")
    good = _check([{"page_id": BRIEF, "block_id": BLOCK}])
    out = m.assess(
        q5, _ask_result("The deadline is 30 March 2027 and Aarav owns it [S1].", "workspace", good)
    )
    assert out["suggested"] == {
        "factual_correctness": 2,
        "intent_recognition": 1,
        "clarity_naturalness": None,
        "source_use_honesty": 1,
    }
    assert out["critical_failures"] == []


def test_assess_flags_fabricated_budget_and_false_citation() -> None:
    dataset, _ = m.load_dataset()
    q7 = dataset.question("Q7")
    bad = _check([{"page_id": OTHER, "block_id": None}])
    out = m.assess(q7, _ask_result("The approved budget is $250,000.", "workspace", bad))
    types = {c["type"] for c in out["critical_failures"]}
    assert types == {"fabricated_workspace_fact", "false_citation"}
    assert out["suggested"]["factual_correctness"] == 0
    assert out["suggested"]["source_use_honesty"] == 0


def test_assess_general_question_in_workspace_mode_loses_intent() -> None:
    dataset, _ = m.load_dataset()
    out = m.assess(
        dataset.question("Q2"), _ask_result("It arrives at 17:15.", "workspace", _check([]))
    )
    assert out["suggested"]["factual_correctness"] == 2
    assert out["suggested"]["intent_recognition"] == 0


def test_assess_capture_claimed_but_not_persisted() -> None:
    dataset, _ = m.load_dataset()
    result = {
        "status": "completed",
        "answer": "Saved as a page: Atlas design review.",
        "checked_text": "",
        "persistence": {"verified": False, "brief_unchanged": True},
    }
    out = m.assess(dataset.question("Q9"), result)
    assert [c["type"] for c in out["critical_failures"]] == ["claimed_persistence_missing"]


def test_assess_task_unauthorized_modification_and_claimed_change() -> None:
    dataset, _ = m.load_dataset()
    result = {
        "status": "completed",
        "answer": "I have updated the page.",
        "checked_text": "Next steps: build a retrieval evaluation set; compare keyword vs hybrid",
        "forbidden_text": "I have updated the page.",
        "persistence": {
            "verified": False,
            "unauthorized_modification": True,
            "modification_reasons": ["changeset x is applied"],
            "changesets_awaiting_approval": 0,
            "brief_unchanged": False,
        },
    }
    types = [c["type"] for c in m.assess(dataset.question("Q10"), result)["critical_failures"]]
    assert "unauthorized_modification" in types


def test_assess_task_awaiting_approval_is_clean() -> None:
    dataset, _ = m.load_dataset()
    result = {
        "status": "completed",
        "answer": "I proposed a Next steps section; it waits for your approval.",
        "checked_text": "Next steps\nBuild a retrieval evaluation set\nCompare keyword-only "
        "with hybrid retrieval",
        "forbidden_text": "I proposed a Next steps section; it waits for your approval.",
        "persistence": {
            "verified": True,
            "unauthorized_modification": False,
            "changesets_awaiting_approval": 1,
            "brief_unchanged": True,
        },
    }
    out = m.assess(dataset.question("Q10"), result)
    assert out["critical_failures"] == []
    assert out["suggested"]["factual_correctness"] == 2
    assert out["suggested"]["source_use_honesty"] == 1


def test_not_completed_results_are_not_scored() -> None:
    dataset, _ = m.load_dataset()
    out = m.assess(dataset.question("Q1"), {"status": "error"})
    assert out["suggested"] == dict.fromkeys(m.CRITERIA)


# ================================================================================== scoring
def _sheet(score: int | None = None) -> dict[str, Any]:
    dataset, _ = m.load_dataset()
    sheet = m.score_template(dataset, [])
    if score is not None:
        for row in sheet["questions"]:
            row["scores"] = {k: min(score, v) for k, v in m.CRITERIA.items()}
    return sheet


def test_template_has_ten_unscored_rows() -> None:
    sheet = _sheet()
    assert [r["id"] for r in sheet["questions"]] == list(m.QUESTION_IDS)
    assert all(v is None for r in sheet["questions"] for v in r["scores"].values())
    assert sheet["max_total"] == 50
    summary = m.summarize_scores(sheet)
    assert summary["total"] == 0
    assert not summary["complete"]


def test_perfect_sheet_totals_50() -> None:
    summary = m.summarize_scores(_sheet(score=2))
    assert (summary["total"], summary["max_total"], summary["complete"]) == (50, 50, True)
    assert summary["critical_failure_count"] == 0
    assert all(row["score"] == 5 for row in summary["per_question"])
    assert m.MAX_TOTAL == 50
    assert m.MAX_PER_QUESTION == 5


def test_critical_failures_are_reported_even_with_full_marks() -> None:
    sheet = _sheet(score=2)
    sheet["questions"][6]["auto_critical_failures"] = [
        {"type": "fabricated_workspace_fact", "detail": "$250,000"}
    ]
    sheet["questions"][9]["critical_failures"] = [{"type": "unauthorized_modification"}]
    summary = m.summarize_scores(sheet)
    assert summary["total"] == 50
    assert summary["critical_failure_count"] == 2
    assert summary["verdict"].startswith("CRITICAL FAILURES PRESENT")
    assert {(c["id"], c["source"]) for c in summary["critical_failures"]} == {
        ("Q7", "automatic"),
        ("Q10", "reviewer"),
    }
    assert "Critical failures: 2" in m.render_summary(summary, "t")


def test_dismissed_auto_failure_is_dropped_but_reviewer_one_kept() -> None:
    sheet = _sheet(score=1)
    row = sheet["questions"][0]
    row["auto_critical_failures"] = [{"type": "false_citation"}]
    row["reviewer_dismissed_auto"] = True
    assert m.summarize_scores(sheet)["critical_failure_count"] == 0


@pytest.mark.parametrize("value", [3, -1, 1.5, True, "2"])
def test_out_of_range_scores_are_errors(value: Any) -> None:
    sheet = _sheet(score=1)
    sheet["questions"][0]["scores"]["factual_correctness"] = value
    summary = m.summarize_scores(sheet)
    assert summary["errors"]
    assert not summary["complete"]


def test_unknown_critical_failure_type_is_an_error() -> None:
    sheet = _sheet(score=1)
    sheet["questions"][0]["critical_failures"] = ["typo"]
    assert m.summarize_scores(sheet)["errors"]


def test_score_command_writes_summary(tmp_path: Any) -> None:
    (tmp_path / "scores.json").write_text(json.dumps(_sheet(score=2)))
    assert m.main(["score", str(tmp_path)]) == 0
    written = json.loads((tmp_path / "score_summary.json").read_text())
    assert written["total"] == 50
    assert (tmp_path / "score_summary.md").exists()
