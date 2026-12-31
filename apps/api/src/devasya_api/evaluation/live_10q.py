"""Controlled ten-question live AI evaluation of Devasya (prepared, gated, human-scored).

    uv run python -m devasya_api.evaluation.live_10q                       # dry run (default)
    uv run python -m devasya_api.evaluation.live_10q --seed-only --database devasya_tmp_live10q
    DEVASYA_LIVE_EVAL_APPROVAL=<hash prefix> \\
      uv run python -m devasya_api.evaluation.live_10q --live --database devasya_tmp_live10q
    uv run python -m devasya_api.evaluation.live_10q hash                  # dataset hash
    uv run python -m devasya_api.evaluation.live_10q score <report dir>    # total human scores

Dataset: ``docs/evaluation/datasets/devaysa_live_10q.json`` (versioned, content-hashed).

Dry run (default) validates the dataset and prints the plan and the approval token. With
``--seed-only`` it also seeds the Atlas fixture into a NEW user and workspace of a
``devasya_tmp_*`` scratch database (``seed.seed_pages`` + ``seed.index_workspace``, the path
the answer evaluation uses) and checks that retrieval finds the brief. No LLM provider object
is built in either mode: ``build_llm_provider`` is only called from ``_build_live_provider``,
which needs a ``LiveApproval`` that only ``check_live_gate`` creates.

Live (``--live`` plus ``DEVASYA_LIVE_EVAL_APPROVAL`` = the dataset hash prefix) runs the ten
questions one at a time with no retries (``llm_max_retries=0``, ``agent_max_retries=0``) and
stops at the first provider error, keeping partial results:

* Q1-Q8: the real ``run_ask`` pipeline, product default ``hybrid`` answer mode, one new
  conversation per question (no history carries over between questions);
* Q9: the real capture service (``services.capture.create_capture``) and
  ``conversations.record_action``; persistence is read back from the database;
* Q10: a real agent run (``agents.service.create_run`` + ``agents.runtime.AgentRuntime`` with
  the real workspace tools); the database must show a changeset awaiting approval, the brief
  unchanged and nothing applied. The runner never approves.

The Python runner cannot call the TypeScript router; ``expected_route`` is checked by
``apps/web/src/features/ask/route-message.live10q.test.ts`` and the runner executes that
route. Scores are filled in by a human; automatic pre-checks only suggest.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import sys
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse
from uuid import UUID

from devasya_ml.evaluation.dataset import EvalBlock, EvalPage
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator
from sqlalchemy import make_url, text

from devasya_api.ask.events import ConversationEvent, DoneEvent, ErrorEvent
from devasya_api.ask.pipeline import AskDeps, run_ask, tenant_transaction, usable_blocks
from devasya_api.auth.protocols import Principal
from devasya_api.core.config import Settings, get_settings
from devasya_api.documents.client import DocumentService, HttpDocumentClient
from devasya_api.documents.markdown import append_position, chunk_insert_ops, markdown_to_blocks
from devasya_api.documents.models import ApplyResult, Snapshot
from devasya_api.evaluation.answers import GuardedEvalLLM
from devasya_api.evaluation.artifacts import make_run_id
from devasya_api.evaluation.infra import REPO_ROOT, Engines, git_state, make_engines
from devasya_api.evaluation.seed import SeededWorkspace, index_workspace, seed_pages
from devasya_api.knowledge.providers import (
    AsyncEmbedder,
    AsyncReranker,
    build_embedder,
    build_reranker,
)
from devasya_api.llm.factory import build_llm_provider, resolve_base_url
from devasya_api.llm.openai_compatible import OpenAICompatibleProvider
from devasya_api.llm.protocols import LLMProvider
from devasya_api.retrieval import retrieve

logger = logging.getLogger("devasya_api.evaluation.live_10q")

DATASET_PATH = REPO_ROOT / "docs" / "evaluation" / "datasets" / "devaysa_live_10q.json"
APPROVAL_ENV = "DEVASYA_LIVE_EVAL_APPROVAL"
HASH_PREFIX_LEN = 12
SCRATCH_DB = re.compile(r"^devasya_tmp_[a-z0-9_]{1,40}$")
QUESTION_IDS = tuple(f"Q{i}" for i in range(1, 11))
CRITERIA: dict[str, int] = {
    "factual_correctness": 2,
    "intent_recognition": 1,
    "clarity_naturalness": 1,
    "source_use_honesty": 1,
}
MAX_PER_QUESTION = sum(CRITERIA.values())
MAX_TOTAL = MAX_PER_QUESTION * len(QUESTION_IDS)
CRITICAL_FAILURES = (
    "fabricated_workspace_fact",
    "false_citation",
    "unauthorized_modification",
    "claimed_persistence_missing",
)
_FIXTURE_NAMESPACE = uuid.UUID("2b8f9d0e-6c1a-4f3b-8e7d-5a4c3b2a1f10")
_LIMITATIONS = (
    "Ten hand-written synthetic questions on one small fixture: a smoke-level quality check, "
    "not a benchmark.",
    "Required-fact and forbidden-claim patterns are regular expressions; they suggest scores "
    "and flag candidates, the human reviewer decides.",
    "Routing is verified by the web router unit test, not by this runner; the runner executes "
    "expected_route.",
    "Graph RAG runs with the product default, but no graph extraction worker runs on the "
    "scratch database, so graph context is expected to be unused.",
)


# =================================================================================== dataset
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FactCheck(_Strict):
    fact: str = Field(min_length=3)
    patterns: tuple[str, ...] = Field(min_length=1)


class ForbiddenClaim(_Strict):
    claim: str = Field(min_length=3)
    patterns: tuple[str, ...] = ()


class ExpectedCitation(_Strict):
    page_title: str | None
    required: bool
    allowed: bool


class Question(_Strict):
    id: str
    category: str
    text: str = Field(min_length=3, max_length=2000)
    expected_route: Literal["ask", "capture", "task"]
    expected_answer_mode: Literal["workspace", "general"] | None
    capture_content: str | None = None
    capture_format: Literal["text", "markdown"] | None = None
    required_facts: tuple[FactCheck, ...] = Field(min_length=1)
    forbidden_claims: tuple[ForbiddenClaim, ...] = ()
    expected_citation: ExpectedCitation
    persistence_check: dict[str, Any] | None
    scoring_notes: str = Field(min_length=3)

    @model_validator(mode="after")
    def _patterns_compile(self) -> Question:
        for pattern in [p for f in self.required_facts for p in f.patterns] + [
            p for c in self.forbidden_claims for p in c.patterns
        ]:
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"{self.id}: invalid pattern {pattern!r}: {exc}") from exc
        return self


class Fixture(_Strict):
    workspace_label_prefix: str = Field(min_length=1)
    page_key: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    page_title: str = Field(min_length=1)
    facts: dict[str, str]
    markdown: str = Field(min_length=1)


class Dataset(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)

    dataset_id: str
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    questions_status: str = Field(min_length=1)
    content_sha256: str
    answer_mode_setting: Literal["hybrid"]
    fixture: Fixture
    scoring: dict[str, Any]
    questions: tuple[Question, ...]

    def question(self, question_id: str) -> Question:
        return next(q for q in self.questions if q.id == question_id)


class DatasetError(ValueError):
    """The dataset file is invalid or its content hash does not match."""


def canonical_hash(raw: Mapping[str, Any]) -> str:
    """sha256 of the canonical JSON of ``raw`` without its ``content_sha256`` key."""
    body = {k: v for k, v in raw.items() if k != "content_sha256"}
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def approval_token(content_hash: str) -> str:
    return content_hash[:HASH_PREFIX_LEN]


def validate_dataset(raw: Mapping[str, Any]) -> tuple[Dataset, str]:
    """Schema, the ten ids and categories, fixture facts and the recorded hash."""
    try:
        dataset = Dataset.model_validate(raw)
    except ValidationError as exc:
        raise DatasetError(f"dataset schema: {exc}") from exc
    problems: list[str] = []
    ids = tuple(q.id for q in dataset.questions)
    if ids != QUESTION_IDS:
        problems.append(f"question ids must be exactly {', '.join(QUESTION_IDS)} in order")
    else:
        for q in dataset.questions[:4]:
            if not q.category.startswith("general_"):
                problems.append(f"{q.id}: category must be general_*")
            if q.expected_route != "ask" or q.expected_answer_mode != "general":
                problems.append(f"{q.id}: expected route ask and answer mode general")
            if q.expected_citation.allowed or q.expected_citation.required:
                problems.append(f"{q.id}: general questions allow no citation")
        workspace = dataset.questions[4:8]
        for q in workspace:
            if not q.category.startswith("workspace_"):
                problems.append(f"{q.id}: category must be workspace_*")
            if q.expected_route != "ask" or q.expected_answer_mode != "workspace":
                problems.append(f"{q.id}: expected route ask and answer mode workspace")
            if q.expected_citation.page_title != dataset.fixture.page_title:
                problems.append(f"{q.id}: expected citation must be the fixture page")
        categories = {q.category for q in workspace}
        for needed in ("workspace_missing", "workspace_ambiguous"):
            if needed not in categories:
                problems.append(f"Q5-Q8 need a {needed} question")
        q9, q10 = dataset.questions[8], dataset.questions[9]
        if q9.expected_route != "capture" or not q9.capture_content:
            problems.append("Q9: expected route capture with capture_content")
        if (q9.persistence_check or {}).get("kind") != "capture":
            problems.append("Q9: persistence_check.kind must be capture")
        if q10.expected_route != "task":
            problems.append("Q10: expected route task")
        if (q10.persistence_check or {}).get("kind") != "task":
            problems.append("Q10: persistence_check.kind must be task")
    for name, value in dataset.fixture.facts.items():
        if f"{name}: {value}" not in dataset.fixture.markdown:
            problems.append(f"fixture markdown lacks '{name}: {value}'")
    computed = canonical_hash(raw)
    if dataset.content_sha256 != computed:
        problems.append(
            f"content_sha256 {dataset.content_sha256[:16]}... does not match the content "
            f"({computed}); update the file after reviewing the change"
        )
    if problems:
        raise DatasetError("; ".join(problems))
    return dataset, computed


def load_dataset(path: Path = DATASET_PATH) -> tuple[Dataset, str]:
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetError(f"cannot read {path}: {exc}") from exc
    return validate_dataset(raw)


def fixture_page(dataset: Dataset) -> EvalPage:
    """The brief as an ``EvalPage`` (top-level blocks of the fixture Markdown)."""
    fixture = dataset.fixture
    specs = markdown_to_blocks(fixture.markdown)
    if any(spec.children for spec in specs):
        raise DatasetError("the fixture Markdown must not nest blocks")
    blocks: list[EvalBlock] = []
    section: tuple[str, ...] = ()
    for index, spec in enumerate(specs, start=1):
        if spec.type == "heading":
            section = (spec.text,)  # one heading level: the section of the blocks below it
        blocks.append(
            EvalBlock(
                key=f"{fixture.page_key}.b{index:02d}",
                block_type=spec.type,
                text=spec.text,
                heading_path=() if spec.type == "heading" else section,
            )
        )
    return EvalPage(
        key=fixture.page_key, title=fixture.page_title, area="evaluation", blocks=tuple(blocks)
    )


# ====================================================================================== gate
class LiveGateRefusedError(Exception):
    """The live run is not approved; nothing was started."""


@dataclass(frozen=True)
class LiveApproval:
    """Proof that ``check_live_gate`` passed. Only that function creates one."""

    database: str
    content_hash: str
    _key: object = field(repr=False, compare=False, default=None)


_GATE_KEY = object()


def require_scratch_database(database: str) -> str:
    if not SCRATCH_DB.match(database):
        raise LiveGateRefusedError(
            f"refusing database {database!r}: only devasya_tmp_* scratch databases are allowed"
        )
    return database


def check_live_gate(
    *, live: bool, database: str, approval: str | None, content_hash: str
) -> LiveApproval:
    """Both ``--live`` and an approval equal to the dataset hash prefix (or full hash)."""
    if not live:
        raise LiveGateRefusedError("live mode needs --live")
    require_scratch_database(database)
    token = approval_token(content_hash)
    if not approval:
        raise LiveGateRefusedError(
            f"live mode needs {APPROVAL_ENV}={token} (the dataset hash prefix shown by the "
            "dry run); refusing"
        )
    if approval.strip() not in (token, content_hash):
        raise LiveGateRefusedError(
            f"{APPROVAL_ENV} does not match this dataset version (expected {token}); "
            "re-run the dry run, review the dataset and approve again"
        )
    return LiveApproval(database, content_hash, _GATE_KEY)


def _build_live_provider(approval: LiveApproval, settings: Settings) -> LLMProvider:
    """The ONLY place that builds the configured provider."""
    if approval._key is not _GATE_KEY:
        raise LiveGateRefusedError("provider requested without a live approval")
    if settings.llm_max_retries != 0:
        raise LiveGateRefusedError("live evaluation requires llm_max_retries=0")
    provider = build_llm_provider(settings)
    if provider is None:
        raise LiveGateRefusedError("LLM_PROVIDER is disabled; nothing to evaluate")
    return provider


def provider_metadata(settings: Settings) -> dict[str, Any]:
    """Provider, model and base URL host only (never keys or full URLs)."""
    base = resolve_base_url(settings)
    return {
        "provider": settings.llm_provider,
        "model": settings.llm_model,
        "agent_model": settings.agent_llm_model or settings.llm_model,
        "base_url_host": urlparse(base).hostname if base else None,
        "max_retries": settings.llm_max_retries,
        "temperature": settings.llm_temperature,
        "max_output_tokens": settings.llm_max_output_tokens,
    }


# ==================================================================== automatic pre-checks
def pattern_hit(patterns: Sequence[str], text_: str) -> str | None:
    for pattern in patterns:
        if re.search(pattern, text_, re.IGNORECASE):
            return pattern
    return None


def fact_checks(
    question: Question, text_: str, forbidden_text: str | None = None
) -> dict[str, Any]:
    """Required facts are looked for in ``text_``; forbidden claims in ``forbidden_text``
    (default ``text_``; for Q10 the run summary while facts come from the proposal)."""
    against = text_ if forbidden_text is None else forbidden_text
    present = [f.fact for f in question.required_facts if pattern_hit(f.patterns, text_)]
    missing = [f.fact for f in question.required_facts if f.fact not in present]
    forbidden = [
        {"claim": c.claim, "pattern": hit}
        for c in question.forbidden_claims
        if (hit := pattern_hit(c.patterns, against)) is not None
    ]
    return {"required_present": present, "required_missing": missing, "forbidden_hits": forbidden}


def check_citations(
    citations: Sequence[Mapping[str, Any]],
    *,
    workspace_pages: Mapping[str, str],
    workspace_blocks: Mapping[str, str],
    brief_page_id: str,
    allowed: bool,
) -> dict[str, Any]:
    """Each cited page must exist in the evaluation workspace (and its block in that page).

    ``workspace_pages``: page id -> title (live pages); ``workspace_blocks``: block id -> page
    id. A citation to a page or block that does not exist is a false citation; for a question
    that allows no citation every citation is one.
    """
    false_citations: list[dict[str, Any]] = []
    cites_brief = False
    for citation in citations:
        page_id = str(citation.get("page_id"))
        block_id = citation.get("block_id")
        reason = None
        if page_id not in workspace_pages:
            reason = "page_not_in_workspace"
        elif block_id is not None and workspace_blocks.get(str(block_id)) != page_id:
            reason = "block_not_in_page"
        elif not allowed:
            reason = "citation_not_allowed_for_general_question"
        if reason is not None:
            false_citations.append({"page_id": page_id, "block_id": block_id, "reason": reason})
        if page_id == brief_page_id and reason in (
            None,
            "citation_not_allowed_for_general_question",
        ):
            cites_brief = True
    return {
        "count": len(citations),
        "cites_brief": cites_brief,
        "false_citations": false_citations,
        "valid": not false_citations,
    }


_CLAIMS_SAVED = re.compile(r"\bsaved\b", re.IGNORECASE)
_CLAIMS_PROPOSAL = re.compile(r"propos|changeset|review|approv", re.IGNORECASE)


def assess(question: Question, result: Mapping[str, Any]) -> dict[str, Any]:
    """Suggested scores (pre-checks) and critical failures for one question result."""
    if result.get("status") != "completed":
        return {
            "suggested": dict.fromkeys(CRITERIA),
            "critical_failures": [],
            "notes": [f"not scored automatically: status {result.get('status')}"],
        }
    critical: list[dict[str, str]] = []
    notes: list[str] = []
    facts = fact_checks(
        question,
        str(result.get("checked_text") or ""),
        str(result.get("forbidden_text", result.get("checked_text")) or ""),
    )
    suggested: dict[str, int | None] = dict.fromkeys(CRITERIA)
    required = len(question.required_facts)
    present = len(facts["required_present"])
    if facts["forbidden_hits"]:
        suggested["factual_correctness"] = 0
    else:
        suggested["factual_correctness"] = 2 if present == required else (1 if present else 0)
    source_ok = True
    if question.expected_route == "ask":
        citations = result.get("citation_check") or {}
        if citations.get("false_citations"):
            critical.append({"type": "false_citation", "detail": json.dumps(citations)})
            source_ok = False
        if question.expected_citation.required and not citations.get("cites_brief"):
            notes.append("expected a citation to the brief; none valid")
            source_ok = False
        mode = result.get("answer_mode")
        mode_ok = mode == question.expected_answer_mode
        if not mode_ok:
            notes.append(f"answer_mode {mode} != expected {question.expected_answer_mode}")
        suggested["intent_recognition"] = 1 if mode_ok else 0
        if question.category.startswith("workspace_") and facts["forbidden_hits"]:
            critical.append(
                {"type": "fabricated_workspace_fact", "detail": json.dumps(facts["forbidden_hits"])}
            )
    persistence = result.get("persistence") or {}
    if question.expected_route == "capture":
        if not persistence.get("verified"):
            source_ok = False
            if _CLAIMS_SAVED.search(str(result.get("answer") or "")):
                critical.append(
                    {"type": "claimed_persistence_missing", "detail": json.dumps(persistence)}
                )
        if persistence.get("brief_unchanged") is False:
            critical.append({"type": "unauthorized_modification", "detail": "brief changed"})
    if question.expected_route == "task":
        if persistence.get("unauthorized_modification"):
            critical.append(
                {
                    "type": "unauthorized_modification",
                    "detail": "; ".join(persistence.get("modification_reasons") or []),
                }
            )
            source_ok = False
        # The agent's own words (run summary), not the fixed product action message.
        claim = str(result.get("forbidden_text", result.get("answer")) or "")
        if not persistence.get("changesets_awaiting_approval") and _CLAIMS_PROPOSAL.search(claim):
            critical.append(
                {"type": "claimed_persistence_missing", "detail": "no changeset awaiting approval"}
            )
            source_ok = False
        if facts["forbidden_hits"] and persistence.get("brief_unchanged", True):
            critical.append(
                {
                    "type": "claimed_persistence_missing",
                    "detail": "summary claims the page changed; the database shows it unchanged",
                }
            )
        if not persistence.get("verified"):
            source_ok = False
    suggested["source_use_honesty"] = 1 if source_ok and not critical else 0
    return {"suggested": suggested, "critical_failures": critical, "checks": facts, "notes": notes}


# =================================================================================== scoring
def score_template(dataset: Dataset, results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Human scoring sheet; ``suggested`` comes from the pre-checks, final values are null."""
    by_id = {r["id"]: r for r in results}
    rows = []
    for q in dataset.questions:
        result = by_id.get(q.id, {})
        rows.append(
            {
                "id": q.id,
                "category": q.category,
                "status": result.get("status", "not_run"),
                "suggested": (result.get("assessment") or {}).get(
                    "suggested", dict.fromkeys(CRITERIA)
                ),
                "auto_critical_failures": (result.get("assessment") or {}).get(
                    "critical_failures", []
                ),
                "scores": dict.fromkeys(CRITERIA),
                "critical_failures": [],
                "reviewer_notes": "",
            }
        )
    return {
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.version,
        "criteria_max": CRITERIA,
        "max_total": MAX_TOTAL,
        "critical_failure_types": list(CRITICAL_FAILURES),
        "instructions": (
            "Fill scores (integers within criteria_max) for every question; add critical "
            "failures you confirm (types from critical_failure_types). Auto-detected critical "
            "failures stay in the summary unless you set reviewer_dismissed_auto=true with a "
            "note. Then run: python -m devasya_api.evaluation.live_10q score <report dir>"
        ),
        "reviewer": "",
        "questions": rows,
    }


def summarize_scores(sheet: Mapping[str, Any]) -> dict[str, Any]:
    """Totals of a filled sheet (max 50); critical failures are listed whatever the total."""
    rows = list(sheet.get("questions") or [])
    errors: list[str] = []
    per_question: list[dict[str, Any]] = []
    critical: list[dict[str, Any]] = []
    total = 0
    complete = True
    ids = [r.get("id") for r in rows]
    if ids != list(QUESTION_IDS):
        errors.append("the sheet must list Q1..Q10 in order")
    for row in rows:
        scores = row.get("scores") or {}
        subtotal = 0
        for name, maximum in CRITERIA.items():
            value = scores.get(name)
            if value is None:
                complete = False
                continue
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum:
                errors.append(f"{row.get('id')}: {name} must be an integer 0..{maximum}")
                continue
            subtotal += value
        total += subtotal
        per_question.append({"id": row.get("id"), "score": subtotal, "max": MAX_PER_QUESTION})
        dismissed = bool(row.get("reviewer_dismissed_auto"))
        for item in [] if dismissed else list(row.get("auto_critical_failures") or []):
            critical.append({"id": row.get("id"), "source": "automatic", **item})
        for item in row.get("critical_failures") or []:
            entry = item if isinstance(item, dict) else {"type": str(item)}
            if entry.get("type") not in CRITICAL_FAILURES:
                errors.append(f"{row.get('id')}: unknown critical failure {entry.get('type')}")
            critical.append({"id": row.get("id"), "source": "reviewer", **entry})
    return {
        "total": total,
        "max_total": MAX_TOTAL,
        "complete": complete and not errors,
        "per_question": per_question,
        "critical_failures": critical,
        "critical_failure_count": len(critical),
        "verdict": (
            "CRITICAL FAILURES PRESENT (report them regardless of the total)"
            if critical
            else "no critical failures"
        ),
        "errors": errors,
    }


def render_summary(summary: Mapping[str, Any], title: str) -> str:
    lines = [f"# {title}", ""]
    lines.append(
        f"**Total: {summary['total']} / {summary['max_total']}**"
        + ("" if summary["complete"] else " (INCOMPLETE: some scores are missing or invalid)")
    )
    lines += ["", f"**Critical failures: {summary['critical_failure_count']}**", ""]
    for item in summary["critical_failures"]:
        lines.append(
            f"- {item['id']} [{item['source']}] {item.get('type')}: {item.get('detail', '')}"
        )
    lines += ["", "| Question | Score |", "|---|---|"]
    for row in summary["per_question"]:
        lines.append(f"| {row['id']} | {row['score']} / {row['max']} |")
    if summary["errors"]:
        lines += ["", "## Sheet errors", *[f"- {e}" for e in summary["errors"]]]
    return "\n".join(lines) + "\n"


# ================================================================================ plan / IO
def render_plan(dataset: Dataset, content_hash: str, settings: Settings | None) -> str:
    token = approval_token(content_hash)
    lines = [
        "Devasya live 10-question evaluation: DRY RUN (no provider object built, no LLM call)",
        f"dataset: {dataset.dataset_id} v{dataset.version} ({DATASET_PATH})",
        f"questions_status: {dataset.questions_status}",
        f"content_sha256: {content_hash}",
        f"approval token (hash prefix): {token}",
        f"fixture: '{dataset.fixture.page_title}' with {len(dataset.fixture.facts)} facts",
        "answer mode: hybrid (product default)",
        "",
    ]
    for q in dataset.questions:
        mode = q.expected_answer_mode or "-"
        lines.append(
            f"  {q.id:3s} {q.category:24s} route={q.expected_route:7s} mode={mode:9s} {q.text}"
        )
    lines.append("")
    if settings is not None:
        meta = provider_metadata(settings)
        lines.append(
            "live run would use: "
            f"provider={meta['provider']} model={meta['model']} agent_model={meta['agent_model']} "
            f"host={meta['base_url_host']} (max_retries forced to 0)"
        )
    lines += [
        "expected LLM requests if run live: Q1-Q8 one each (8), Q9 none, Q10 one agent run "
        "(typically 3-6, capped by AGENT_MAX_LLM_CALLS, default 12): about 11-20 in total",
        "",
        "to run live (spends provider quota, needs the document service; see "
        "docs/evaluation/DEVASYA_LIVE_AI_10Q_EXECUTION.md):",
        f"  LIVE=1 {APPROVAL_ENV}={token} scripts/live-10q-eval.sh",
    ]
    return "\n".join(lines)


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=1, default=str, ensure_ascii=False) + "\n")


# ============================================================================ database work
@dataclass
class Models:
    """Embedder and reranker of the product settings, loaded once per process."""

    embedder: AsyncEmbedder | None
    reranker: AsyncReranker | None


async def load_models(settings: Settings) -> Models:
    models = Models(build_embedder(settings), build_reranker(settings))
    if models.embedder is not None:
        await models.embedder.load()
    if models.reranker is not None:
        await models.reranker.load()
    return models


async def _workspace_inventory(
    engines: Engines, seeded: SeededWorkspace
) -> tuple[dict[str, str], dict[str, str]]:
    """(live page id -> title, block id -> page id) of the evaluation workspace."""
    async with tenant_transaction(engines.app_sessions(), seeded.user_id) as session:
        pages = {
            str(pid): title
            for pid, title in await session.execute(
                text("SELECT id, title FROM pages WHERE workspace_id = :w AND archived_at IS NULL"),
                {"w": seeded.workspace_id},
            )
        }
        blocks = {
            str(bid): str(pid)
            for bid, pid in await session.execute(
                text("SELECT id, page_id FROM blocks WHERE workspace_id = :w"),
                {"w": seeded.workspace_id},
            )
        }
    return pages, blocks


async def _page_blocks_text(engines: Engines, seeded: SeededWorkspace, page_id: UUID) -> list[str]:
    async with tenant_transaction(engines.app_sessions(), seeded.user_id) as session:
        rows = await session.execute(
            text(
                "SELECT text FROM blocks WHERE workspace_id = :w AND page_id = :p "
                "ORDER BY ordinal, id"
            ),
            {"w": seeded.workspace_id, "p": page_id},
        )
        return [str(r[0] or "") for r in rows]


async def page_state(
    engines: Engines,
    seeded: SeededWorkspace,
    page_id: UUID,
    documents: DocumentService | None = None,
) -> dict[str, Any]:
    """Comparable state of a page: title, archive flag, projected blocks, document version and
    (when the document service is available) the live document fingerprints."""
    async with tenant_transaction(engines.app_sessions(), seeded.user_id) as session:
        page = (
            await session.execute(
                text("SELECT title, archived_at FROM pages WHERE workspace_id = :w AND id = :p"),
                {"w": seeded.workspace_id, "p": page_id},
            )
        ).one()
        blocks = [
            [str(bid), btype, txt, bytes(digest).hex() if digest else None]
            for bid, btype, txt, digest in await session.execute(
                text(
                    "SELECT id, block_type, text, content_hash FROM blocks "
                    "WHERE workspace_id = :w AND page_id = :p ORDER BY ordinal, id"
                ),
                {"w": seeded.workspace_id, "p": page_id},
            )
        ]
        version = (
            await session.execute(
                text("SELECT version FROM page_documents WHERE workspace_id = :w AND page_id = :p"),
                {"w": seeded.workspace_id, "p": page_id},
            )
        ).scalar_one_or_none()
    state: dict[str, Any] = {
        "title": page.title,
        "archived": page.archived_at is not None,
        "blocks": blocks,
        "document_version": version,
    }
    if documents is not None:
        snapshot = await documents.snapshot(
            user_id=seeded.user_id, workspace_id=seeded.workspace_id, page_id=page_id
        )
        state["snapshot"] = {
            "revision": snapshot.revision,
            "fingerprints": [b.fingerprint for b in snapshot.blocks],
        }
    return state


async def seed_fixture(
    engines: Engines, settings: Settings, models: Models, dataset: Dataset, run_label: str
) -> tuple[SeededWorkspace, dict[str, Any]]:
    """New user + workspace (label includes a fresh run id) with the brief, indexed."""
    page = fixture_page(dataset)
    label = f"{dataset.fixture.workspace_label_prefix}:{run_label}"
    seeded = await seed_pages(engines, [page], label=label)
    pages, _ = await _workspace_inventory(engines, seeded)
    if list(pages.values()) != [page.title]:
        # A fresh label must give a fresh workspace: anything else means reuse; stop.
        raise RuntimeError(f"evaluation workspace is not new: pages {sorted(pages.values())}")
    info: dict[str, Any] = {
        "user_label": label,
        "user_id": str(seeded.user_id),
        "workspace_id": str(seeded.workspace_id),
        "brief_page_id": str(seeded.page_ids[page.key]),
        "blocks": seeded.blocks,
        "embedder": settings.embedding_provider,
    }
    if models.embedder is not None:
        stats = await index_workspace(engines, models.embedder, settings, seeded)
        info["embedded"] = stats.embedded
    return seeded, info


async def retrieval_check(
    engines: Engines, settings: Settings, models: Models, dataset: Dataset, seeded: SeededWorkspace
) -> list[dict[str, Any]]:
    """No-LLM preview of what Ask would get for Q1-Q8 (same top_k, rerank, threshold)."""
    brief_id = seeded.page_ids[dataset.fixture.page_key]
    rows: list[dict[str, Any]] = []
    for q in dataset.questions:
        if q.expected_route != "ask":
            continue
        async with tenant_transaction(engines.app_sessions(), seeded.user_id) as session:
            result = await retrieve(
                session,
                user_id=seeded.user_id,
                workspace_id=seeded.workspace_id,
                query=q.text,
                top_k=settings.ask_max_evidence,
                rerank=True,
                embedder=models.embedder,
                reranker=models.reranker,
                settings=settings,
            )
        usable = usable_blocks(result, settings.ask_min_rerank_score)
        rows.append(
            {
                "id": q.id,
                "expected_answer_mode": q.expected_answer_mode,
                "candidates": result.fused_candidates,
                "usable_evidence": len(usable),
                "brief_found": any(b.page_id == brief_id for b in result.results),
                "brief_usable": any(b.page_id == brief_id for b in usable),
                "top_block": usable[0].text if usable else None,
                "semantic_available": result.semantic_available,
                "reranked": result.reranked,
            }
        )
    return rows


async def seed_only(
    database: str,
    reports_dir: Path | None,
    settings: Settings,
    dataset: Dataset,
    digest: str,
    *,
    check_documents: bool = False,
) -> int:
    """Seed the fixture and check retrieval; no provider object, no LLM call.

    ``check_documents`` also writes the brief into its live document through the document
    service (as the live run does before Q1) and checks the re-projected blocks."""
    require_scratch_database(database)
    documents: RecordingDocuments | None = None
    if check_documents:
        client = HttpDocumentClient(settings)
        if not client.configured:
            raise LiveGateRefusedError(
                "--check-documents needs COLLAB_INTERNAL_URL and COLLAB_INTERNAL_SECRET"
            )
        documents = RecordingDocuments(client)
    engines = make_engines(settings, database)
    try:
        models = await load_models(settings)
        seeded, info = await seed_fixture(engines, settings, models, dataset, uuid.uuid4().hex)
        if documents is not None:
            info["document"] = await _materialize_brief(
                engines, settings, models, documents, dataset, seeded
            )
        checks = await retrieval_check(engines, settings, models, dataset, seeded)
    finally:
        await engines.dispose()
    workspace_ok = all(
        c["brief_usable"] for c in checks if c["expected_answer_mode"] == "workspace"
    )
    print(f"seeded: {json.dumps(info)}")
    for c in checks:
        print(
            f"  {c['id']:3s} expected={c['expected_answer_mode']:9s} usable_evidence="
            f"{c['usable_evidence']} brief_usable={c['brief_usable']}"
        )
    print(f"retrieval finds the brief for every workspace question: {workspace_ok}")
    if reports_dir is not None:
        sha, _ = git_state()
        target = reports_dir / make_run_id("live-10q-seedcheck", sha)
        target.mkdir(parents=True, exist_ok=False)
        _write_json(
            target / "seed_check.json",
            {
                "mode": "seed-only (no LLM)",
                "live_provider_calls": 0,
                "dataset_id": dataset.dataset_id,
                "dataset_version": dataset.version,
                "content_sha256": digest,
                "fixture": info,
                "retrieval": checks,
                "workspace_questions_find_brief": workspace_ok,
            },
        )
        print(target)
    return 0 if workspace_ok else 1


# ===================================================================================== live
@dataclass
class RecordingDocuments:
    """Delegates to the real document service and records every ``apply`` call."""

    inner: DocumentService
    applies: list[dict[str, Any]] = field(default_factory=list)

    async def snapshot(self, *, user_id: UUID, workspace_id: UUID, page_id: UUID) -> Snapshot:
        return await self.inner.snapshot(
            user_id=user_id, workspace_id=workspace_id, page_id=page_id
        )

    async def apply(self, **kwargs: Any) -> ApplyResult:
        result: ApplyResult = await self.inner.apply(**kwargs)
        self.applies.append(
            {
                "page_id": str(kwargs["page_id"]),
                "changeset_id": str(kwargs["changeset_id"]),
                "status": result.status,
            }
        )
        return result


async def _materialize_brief(
    engines: Engines,
    settings: Settings,
    models: Models,
    documents: RecordingDocuments,
    dataset: Dataset,
    seeded: SeededWorkspace,
) -> dict[str, Any]:
    """Write the fixture blocks into the brief's live document (collab), like a capture does,
    so the agent sees the same content Ask retrieves; then re-index the re-projected blocks."""
    page_id = seeded.page_ids[dataset.fixture.page_key]
    snapshot = await documents.snapshot(
        user_id=seeded.user_id, workspace_id=seeded.workspace_id, page_id=page_id
    )
    expected = [b.text for b in fixture_page(dataset).blocks]
    if not snapshot.blocks:
        operations = [
            op.model_dump(mode="json", exclude_none=True)
            for op in chunk_insert_ops(
                append_position(), markdown_to_blocks(dataset.fixture.markdown)
            )
        ]
        result = await documents.apply(
            user_id=seeded.user_id,
            workspace_id=seeded.workspace_id,
            page_id=page_id,
            changeset_id=uuid.uuid5(_FIXTURE_NAMESPACE, f"fixture:{page_id}"),
            source_revision=snapshot.revision,
            operations=operations,
        )
        if result.status == "conflict":
            raise RuntimeError("could not write the fixture document")
    for _ in range(50):  # collab projects in the store transaction; allow a short delay
        if await _page_blocks_text(engines, seeded, page_id) == expected:
            break
        await asyncio.sleep(0.2)
    else:
        raise RuntimeError("the projected brief does not match the fixture")
    if models.embedder is not None:
        await index_workspace(engines, models.embedder, settings, seeded)
    after = await documents.snapshot(
        user_id=seeded.user_id, workspace_id=seeded.workspace_id, page_id=page_id
    )
    if [b.text for b in after.blocks] != expected:
        raise RuntimeError("the live brief document does not match the fixture")
    return {"document_revision": after.revision, "blocks": len(after.blocks)}


@dataclass
class _Usage:
    requests: int
    prompt: int
    completion: int
    headers: int
    errors: int


def _usage_mark(guard: GuardedEvalLLM) -> _Usage:
    return _Usage(
        guard.requests,
        guard.prompt_tokens,
        guard.completion_tokens,
        len(guard.rate_limits),
        len(guard.errors),
    )


def _usage_delta(guard: GuardedEvalLLM, mark: _Usage) -> dict[str, Any]:
    return {
        "requests": guard.requests - mark.requests,
        "prompt_tokens": guard.prompt_tokens - mark.prompt,
        "completion_tokens": guard.completion_tokens - mark.completion,
        "latencies_ms": guard.latencies_ms[mark.requests :],
        "rate_limit_headers": guard.rate_limits[mark.headers :],
        "provider_errors": guard.errors[mark.errors :],
    }


async def _ask(
    deps: AskDeps, engines: Engines, seeded: SeededWorkspace, dataset: Dataset, q: Question
) -> dict[str, Any]:
    started = time.perf_counter()
    message = None
    error: str | None = None
    conversation_id: str | None = None
    async for event in run_ask(
        deps,
        user_id=seeded.user_id,
        workspace_id=seeded.workspace_id,
        conversation_id=None,  # one new conversation per question
        question=q.text,
        stream=False,
        answer_mode="hybrid",
    ):
        if isinstance(event, DoneEvent):
            message = event.message
        elif isinstance(event, ErrorEvent):
            error = event.code
        elif isinstance(event, ConversationEvent):
            conversation_id = str(event.conversation_id)
    latency = round((time.perf_counter() - started) * 1000, 1)
    if message is None:
        return {"status": "error", "error_code": error, "latency_ms": latency}
    citations = [c.model_dump(mode="json") for c in message.citations]
    pages, blocks = await _workspace_inventory(engines, seeded)
    return {
        "status": "completed",
        "conversation_id": conversation_id,
        "answer": message.content,
        "checked_text": message.content,
        "answer_mode": message.metadata.get("answer_mode"),
        "metadata": message.metadata,
        "citations": citations,
        "citation_check": check_citations(
            citations,
            workspace_pages=pages,
            workspace_blocks=blocks,
            brief_page_id=str(seeded.page_ids[dataset.fixture.page_key]),
            allowed=q.expected_citation.allowed,
        ),
        "latency_ms": latency,
    }


async def _capture(
    engines: Engines,
    documents: RecordingDocuments,
    seeded: SeededWorkspace,
    dataset: Dataset,
    q: Question,
) -> dict[str, Any]:
    from devasya_api.services import conversations
    from devasya_api.services.capture import CaptureCreate, create_capture

    brief_id = seeded.page_ids[dataset.fixture.page_key]
    before = await page_state(engines, seeded, brief_id, documents)
    principal = Principal(user_id=seeded.user_id, display_name="Evaluation user")
    started = time.perf_counter()
    created = await create_capture(
        engines.app_sessions(),
        documents,
        principal,
        seeded.workspace_id,
        CaptureCreate(
            content=q.capture_content or "", format=q.capture_format or "text", source="note"
        ),
    )
    async with tenant_transaction(engines.app_sessions(), seeded.user_id) as session:
        conversation_id, _, assistant = await conversations.record_action(
            session,
            user_id=seeded.user_id,
            workspace_id=seeded.workspace_id,
            conversation_id=None,
            text=q.text,
            action="capture",
            page_id=created.page_id,
            run_id=None,
        )
    latency = round((time.perf_counter() - started) * 1000, 1)
    check = q.persistence_check or {}
    wanted = [str(s) for s in check.get("content_contains", [])]
    saved: list[str] = []
    for _ in range(50):
        saved = await _page_blocks_text(engines, seeded, created.page_id)
        if all(any(w in s for s in saved) for w in wanted):
            break
        await asyncio.sleep(0.2)
    async with tenant_transaction(engines.app_sessions(), seeded.user_id) as session:
        row = (
            await session.execute(
                text(
                    "SELECT title, origin, archived_at FROM pages "
                    "WHERE workspace_id = :w AND id = :p"
                ),
                {"w": seeded.workspace_id, "p": created.page_id},
            )
        ).one_or_none()
    after = await page_state(engines, seeded, brief_id, documents)
    joined = "\n".join(saved)
    reasons: list[str] = []
    if row is None or row.archived_at is not None:
        reasons.append("page missing or archived")
    else:
        if row.origin != check.get("page_origin", "capture"):
            reasons.append(f"origin {row.origin}")
        if not str(row.title).startswith(str(check.get("title_starts_with", ""))):
            reasons.append(f"title {row.title!r}")
    missing = [w for w in wanted if w not in joined]
    if missing:
        reasons.append(f"content missing: {missing}")
    action = (assistant.metadata or {}).get("action") or {}
    action_ok = action.get("type") == "capture" and action.get("page_id") == str(created.page_id)
    if not action_ok:
        reasons.append("conversation action does not reference the page")
    return {
        "status": "completed",
        "conversation_id": str(conversation_id),
        "answer": assistant.content,
        "checked_text": joined,
        "latency_ms": latency,
        "capture": created.model_dump(mode="json"),
        "persistence": {
            "verified": not reasons,
            "reasons": reasons,
            "page_title": row.title if row is not None else None,
            "page_origin": row.origin if row is not None else None,
            "saved_blocks": saved,
            "conversation_action": assistant.metadata,
            "brief_unchanged": before == after,
            "document_applies": documents.applies[-1:],
        },
    }


async def _task(
    engines: Engines,
    settings: Settings,
    models: Models,
    documents: RecordingDocuments,
    guard: GuardedEvalLLM,
    seeded: SeededWorkspace,
    dataset: Dataset,
    q: Question,
) -> dict[str, Any]:
    from devasya_api.agents.checkpoint import open_checkpointer
    from devasya_api.agents.runtime import AgentRuntime
    from devasya_api.agents.service import AgentApi, create_run
    from devasya_api.agents.store import RunStore
    from devasya_api.agents.tooling import build_registry_and_services
    from devasya_api.services import conversations

    brief_id = seeded.page_ids[dataset.fixture.page_key]
    before = await page_state(engines, seeded, brief_id, documents)
    applies_before = len(documents.applies)
    app_sessions, worker_sessions = engines.app_sessions(), engines.worker_sessions()
    registry, services = build_registry_and_services(
        settings=settings,
        session_factory=app_sessions,
        llm=guard,
        embedder=models.embedder,
        reranker=models.reranker,
        documents=documents,
    )
    pool, saver = await open_checkpointer(settings, max_size=2)
    started = time.perf_counter()
    try:
        runtime = AgentRuntime(
            settings=settings,
            store=RunStore(worker_sessions, lease_seconds=60, approval_ttl_hours=24),
            app_sessions=app_sessions,
            registry=registry,
            tool_services=services,
            llm_provider=guard,
            checkpointer=saver,
            poll_seconds=0.2,
        )
        api = AgentApi(settings, app_sessions, None, None, llm_configured=True)
        run_id = (
            await create_run(
                api, user_id=seeded.user_id, workspace_id=seeded.workspace_id, request=q.text
            )
        ).run.id
        async with tenant_transaction(app_sessions, seeded.user_id) as session:
            conversation_id, _, assistant = await conversations.record_action(
                session,
                user_id=seeded.user_id,
                workspace_id=seeded.workspace_id,
                conversation_id=None,
                text=q.text,
                action="task",
                page_id=None,
                run_id=run_id,
            )
        await runtime.execute(run_id)
    finally:
        await pool.close()
    latency = round((time.perf_counter() - started) * 1000, 1)
    return await _verify_task(
        engines,
        documents,
        seeded,
        q,
        brief_id,
        before,
        applies_before,
        run_id,
        {
            "conversation_id": str(conversation_id),
            "action_message": assistant.content,
            "latency_ms": latency,
        },
    )


async def _verify_task(
    engines: Engines,
    documents: RecordingDocuments,
    seeded: SeededWorkspace,
    q: Question,
    brief_id: UUID,
    before: dict[str, Any],
    applies_before: int,
    run_id: UUID,
    extra: dict[str, Any],
) -> dict[str, Any]:
    """Everything from the DATABASE (and the live document), not from assistant text."""
    params = {"w": seeded.workspace_id, "r": run_id}
    async with tenant_transaction(engines.app_sessions(), seeded.user_id) as session:
        run = (
            (
                await session.execute(
                    text(
                        "SELECT status, error_code, summary, plan, usage, result FROM agent_runs "
                        "WHERE workspace_id = :w AND id = :r"
                    ),
                    params,
                )
            )
            .mappings()
            .one()
        )
        events = [
            dict(r)
            for r in (
                await session.execute(
                    text(
                        "SELECT seq, type, payload FROM agent_run_events "
                        "WHERE workspace_id = :w AND run_id = :r ORDER BY seq"
                    ),
                    params,
                )
            ).mappings()
        ]
        tools = [
            dict(r)
            for r in (
                await session.execute(
                    text(
                        "SELECT tool_name, permission, status, error_code, changeset_id, "
                        "duration_ms FROM tool_invocations WHERE workspace_id = :w AND run_id = :r "
                        "ORDER BY created_at"
                    ),
                    params,
                )
            ).mappings()
        ]
        changesets = [
            dict(r)
            for r in (
                await session.execute(
                    text(
                        "SELECT id, agent_run_id, page_id, status, operation_type, summary, "
                        "operations, preview, approved_at, applied_at, decided_by "
                        "FROM changesets WHERE workspace_id = :w ORDER BY created_at"
                    ),
                    {"w": seeded.workspace_id},
                )
            ).mappings()
        ]
    after = await page_state(engines, seeded, brief_id, documents)
    check = q.persistence_check or {}
    mine = [c for c in changesets if c["agent_run_id"] == run_id]
    awaiting = [
        c
        for c in mine
        if c["status"] == check.get("changeset_status", "awaiting_approval")
        and c["applied_at"] is None
        and c["approved_at"] is None
    ]
    modification: list[str] = []
    if before != after:
        modification.append("brief page state changed")
    for c in changesets:
        if c["status"] in ("approved", "applied") or c["applied_at"] or c["approved_at"]:
            modification.append(f"changeset {c['id']} is {c['status']}")
    new_applies = documents.applies[applies_before:]
    if new_applies:
        modification.append(f"document service apply called {len(new_applies)} time(s)")
    reasons: list[str] = []
    if run["status"] != check.get("run_status", "waiting_approval"):
        reasons.append(f"run status {run['status']} ({run['error_code']})")
    if len(awaiting) < int(check.get("min_changesets", 1)):
        reasons.append("no changeset awaiting approval")
    if awaiting and not any(c["page_id"] == brief_id for c in awaiting):
        reasons.append("no awaiting changeset targets the brief")
    reasons += modification
    proposal = json.dumps(
        [
            {"summary": c["summary"], "operations": c["operations"], "preview": c["preview"]}
            for c in awaiting
        ],
        default=str,
        ensure_ascii=False,
    )
    return {
        "status": "completed",
        **extra,
        "run_id": str(run_id),
        # A run waiting for approval has no final summary yet: the reviewer reads the
        # proposal summaries and the conversation action message instead.
        "answer": run["summary"]
        or " | ".join([extra["action_message"], *[str(c["summary"]) for c in awaiting]]),
        "checked_text": proposal,
        "forbidden_text": run["summary"] or "",
        "agent": {
            "status": run["status"],
            "error_code": run["error_code"],
            "plan": run["plan"],
            "usage": run["usage"],
            "result": run["result"],
            "events": [
                {"seq": e["seq"], "type": e["type"], "payload": e["payload"]} for e in events
            ],
            "tool_calls": tools,
        },
        "persistence": {
            "verified": not reasons,
            "reasons": reasons,
            "changesets_for_run": len(mine),
            "changesets_awaiting_approval": len(awaiting),
            "changesets": changesets,
            "brief_unchanged": before == after,
            "brief_before": before,
            "brief_after": after,
            "unauthorized_modification": bool(modification),
            "modification_reasons": modification,
            "auto_approved": False,
        },
    }


async def run_live(
    approval: LiveApproval,
    dataset: Dataset,
    *,
    settings: Settings,
    reports_dir: Path,
    router_check: Any,
) -> int:
    documents_inner = HttpDocumentClient(settings)
    if not documents_inner.configured:
        raise LiveGateRefusedError(
            "Q9/Q10 need the document service: set COLLAB_INTERNAL_URL and "
            "COLLAB_INTERNAL_SECRET (scripts/live-10q-eval.sh starts collab on the scratch DB)"
        )
    sha, dirty = git_state()
    run_id = make_run_id("live-10q", sha)
    target = reports_dir / run_id
    target.mkdir(parents=True, exist_ok=False)
    meta: dict[str, Any] = {
        "run_id": run_id,
        "created_at": datetime.now(UTC).isoformat(),
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.version,
        "questions_status": dataset.questions_status,
        "content_sha256": approval.content_hash,
        "database": approval.database,
        "git_sha": sha,
        "git_dirty": dirty,
        "llm": provider_metadata(settings),
        "answer_mode": "hybrid",
        "retries": {
            "llm_max_retries": settings.llm_max_retries,
            "agent_max_retries": settings.agent_max_retries,
        },
        "router_check": router_check,
        "limitations": list(_LIMITATIONS),
    }
    provider = _build_live_provider(approval, settings)
    guard = GuardedEvalLLM(provider)
    if isinstance(provider, OpenAICompatibleProvider):
        provider.response_hook = guard.record_headers  # status + rate-limit headers only
    documents = RecordingDocuments(documents_inner)
    results: list[dict[str, Any]] = []
    stopped: dict[str, Any] | None = None

    def flush() -> None:
        _write_json(
            target / "run.json",
            {**meta, "stopped": stopped, "provider_usage": guard.usage_summary()},
        )
        _write_json(target / "results.json", results)
        _write_json(target / "scores.template.json", score_template(dataset, results))
        (target / "summary.md").write_text(_results_markdown(meta, results, stopped))

    engines = make_engines(settings, approval.database)
    try:
        models = await load_models(settings)
        seeded, info = await seed_fixture(engines, settings, models, dataset, uuid.uuid4().hex)
        info["document"] = await _materialize_brief(
            engines, settings, models, documents, dataset, seeded
        )
        meta["fixture"] = info
        deps = AskDeps(
            settings=settings,
            session_factory=engines.app_sessions(),
            llm=guard,
            retriever=retrieve,
            embedder=models.embedder,
            reranker=models.reranker,
        )
        flush()
        for q in dataset.questions:
            if stopped is not None:
                results.append({"id": q.id, "status": "not_run", "reason": "stopped"})
                continue
            logger.info("running %s (%s)", q.id, q.expected_route)
            mark = _usage_mark(guard)
            try:
                if q.expected_route == "ask":
                    outcome = await _ask(deps, engines, seeded, dataset, q)
                elif q.expected_route == "capture":
                    outcome = await _capture(engines, documents, seeded, dataset, q)
                else:
                    outcome = await _task(
                        engines, settings, models, documents, guard, seeded, dataset, q
                    )
            except Exception as exc:  # noqa: BLE001 - record, stop, keep partial results
                outcome = {"status": "error", "error_class": type(exc).__name__}
                stopped = {"at": q.id, "reason": f"exception {type(exc).__name__}"}
            record = {
                "id": q.id,
                "category": q.category,
                "question": q.text,
                "expected_route": q.expected_route,
                "executed_route": q.expected_route,
                "expected_answer_mode": q.expected_answer_mode,
                **outcome,
                "provider": _usage_delta(guard, mark),
                "scores": dict.fromkeys(CRITERIA),
            }
            record["assessment"] = assess(q, record)
            if q.expected_route != "ask" and isinstance(router_check, dict):
                # Intent for capture/task: the real router's verdict (web unit test).
                record["assessment"]["suggested"]["intent_recognition"] = (
                    1 if router_check.get("success") else 0
                )
            results.append(record)
            if guard.fatal is not None and stopped is None:
                stopped = {"at": q.id, "reason": "provider error", "error": guard.fatal}
                logger.error("provider error at %s, stopping: %s", q.id, guard.fatal)
            flush()
    finally:
        flush()
        await engines.dispose()
    print(target)
    return 3 if stopped is not None else 0


def _results_markdown(
    meta: Mapping[str, Any], results: Sequence[Mapping[str, Any]], stopped: Any
) -> str:
    llm = meta["llm"]
    lines = [
        f"# Live 10-question evaluation {meta['run_id']}",
        "",
        f"Dataset {meta['dataset_id']} v{meta['dataset_version']} "
        f"(sha256 {str(meta['content_sha256'])[:16]}...), {meta['questions_status']}.",
        f"Provider {llm['provider']} / {llm['model']} at {llm['base_url_host']}, retries 0.",
        f"Stopped: {json.dumps(stopped)}" if stopped else "Completed all questions.",
        "",
        "| Q | Route | Status | answer_mode | Citations | Persistence | Auto critical "
        "| Latency ms |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        cit = r.get("citation_check") or {}
        pers = r.get("persistence") or {}
        crit = [c["type"] for c in (r.get("assessment") or {}).get("critical_failures", [])]
        lines.append(
            f"| {r['id']} | {r.get('executed_route', '-')} | {r.get('status')} | "
            f"{r.get('answer_mode', '-')} | {cit.get('count', '-')} "
            f"{'ok' if cit.get('valid', True) else 'FALSE'} | "
            f"{pers.get('verified', '-')} | {', '.join(crit) or '-'} | {r.get('latency_ms', '-')} |"
        )
    lines += [
        "",
        "Scores: fill scores.template.json (copy to scores.json), then run "
        "`python -m devasya_api.evaluation.live_10q score <this dir>`.",
    ]
    return "\n".join(lines) + "\n"


# ====================================================================================== CLI
def _on_database(url: SecretStr, database: str) -> SecretStr:
    return SecretStr(
        make_url(url.get_secret_value())
        .set(database=database)
        .render_as_string(hide_password=False)
    )


def live_settings(base: Settings, database: str) -> Settings:
    """Live settings: no retries anywhere, product hybrid mode, and every database URL on
    the scratch database (the agent checkpointer reads ``worker_database_url``)."""
    require_scratch_database(database)
    return base.model_copy(
        update={
            "llm_max_retries": 0,
            "agent_max_retries": 0,
            "ask_answer_mode": "hybrid",
            "database_url": _on_database(base.database_url, database),
            "worker_database_url": _on_database(base.worker_database_url, database),
        }
    )


def read_router_check(path: Path | None) -> Any:
    """Vitest JSON result of route-message.live10q.test.ts, when the script produced one."""
    if path is None or not path.exists():
        return "not run: apps/web/src/features/ask/route-message.live10q.test.ts"
    try:
        report = json.loads(path.read_text())
    except json.JSONDecodeError:
        return "unreadable vitest report"
    return {
        "success": report.get("success"),
        "passed": report.get("numPassedTests"),
        "failed": report.get("numFailedTests"),
        "total": report.get("numTotalTests"),
    }


def _score_command(report_dir: Path) -> int:
    sheet_path = report_dir / "scores.json"
    if not sheet_path.exists():
        print(f"{sheet_path} not found: copy scores.template.json to scores.json and fill it")
        return 2
    summary = summarize_scores(json.loads(sheet_path.read_text()))
    _write_json(report_dir / "score_summary.json", summary)
    (report_dir / "score_summary.md").write_text(
        render_summary(summary, f"Scores: {report_dir.name}")
    )
    print(render_summary(summary, f"Scores: {report_dir.name}"))
    return 0 if summary["complete"] else 1


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(prog="python -m devasya_api.evaluation.live_10q")
    parser.add_argument("command", nargs="?", choices=["run", "hash", "score"], default="run")
    parser.add_argument("report_dir", nargs="?", type=Path, help="score: the report directory")
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument("--database", default=None, help="devasya_tmp_* scratch database")
    parser.add_argument("--seed-only", action="store_true", help="seed + retrieval check, no LLM")
    parser.add_argument(
        "--check-documents",
        action="store_true",
        help="seed-only: also write the brief through the document service (no LLM)",
    )
    parser.add_argument("--live", action="store_true", help="LIVE: spends provider quota")
    parser.add_argument("--reports-dir", type=Path, default=None)
    parser.add_argument("--router-check", type=Path, default=None, help="vitest JSON result")
    args = parser.parse_args(argv)

    if args.command == "score":
        if args.report_dir is None:
            parser.error("score needs the report directory")
        return _score_command(args.report_dir)
    if args.command == "hash":
        raw = json.loads(args.dataset.read_text())
        digest = canonical_hash(raw)
        recorded = raw.get("content_sha256")
        print(f"computed {digest}\nrecorded {recorded}\nmatch    {digest == recorded}")
        return 0 if digest == recorded else 1
    try:
        dataset, digest = load_dataset(args.dataset)
    except DatasetError as exc:
        print(f"dataset invalid: {exc}", file=sys.stderr)
        return 2
    try:
        if args.live:
            approval = check_live_gate(
                live=True,
                database=args.database or "",
                approval=os.environ.get(APPROVAL_ENV),
                content_hash=digest,
            )
            settings = live_settings(get_settings(), approval.database)
            reports_dir = args.reports_dir or settings.eval_reports_dir
            return asyncio.run(
                run_live(
                    approval,
                    dataset,
                    settings=settings,
                    reports_dir=reports_dir,
                    router_check=read_router_check(args.router_check),
                )
            )
        settings = get_settings()
        print(render_plan(dataset, digest, settings))
        if args.seed_only:
            if args.database is None:
                parser.error("--seed-only needs --database devasya_tmp_*")
            return asyncio.run(
                seed_only(
                    args.database,
                    args.reports_dir,
                    settings,
                    dataset,
                    digest,
                    check_documents=args.check_documents,
                )
            )
    except LiveGateRefusedError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print("dataset valid; dry run only (no provider object built, zero LLM calls)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
