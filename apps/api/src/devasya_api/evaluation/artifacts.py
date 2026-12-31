"""Write report artifacts: ``<reports_dir>/<run_id>/report.json`` and ``report.md``."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from devasya_ml.evaluation.render import render_markdown
from devasya_ml.evaluation.report import EvaluationReport


def make_run_id(kind: str, git_sha: str, now: datetime | None = None) -> str:
    moment = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    return f"{kind.replace('_', '-')}-{moment}-{git_sha[:7]}"


def write_report(report: EvaluationReport, reports_dir: Path) -> Path:
    target = reports_dir / report.run_id
    target.mkdir(parents=True, exist_ok=False)
    (target / "report.json").write_text(report.model_dump_json(indent=1) + "\n")
    (target / "report.md").write_text(render_markdown(report))
    return target
