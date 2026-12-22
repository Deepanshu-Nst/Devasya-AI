"""Shared helpers for training / evaluation entrypoints: git state, environment, reports."""

from __future__ import annotations

import json
import platform
import random
import subprocess  # noqa: S404 - fixed argument lists only
from datetime import UTC, datetime
from pathlib import Path

from devasya_ml.evaluation.render import render_markdown
from devasya_ml.evaluation.report import Environment, EvaluationReport

ML_ROOT = Path(__file__).resolve().parents[3]
REPORTS_DIR = ML_ROOT / "evaluation" / "reports"
ARTIFACTS_DIR = ML_ROOT / "artifacts"


def _run(args: list[str]) -> str:
    try:
        return subprocess.run(  # noqa: S603
            args, cwd=ML_ROOT, capture_output=True, text=True, check=False, timeout=10
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def git_sha() -> str:
    return _run(["git", "rev-parse", "HEAD"]) or "0000000"


def git_dirty() -> bool:
    return bool(_run(["git", "status", "--porcelain", "--untracked-files=no"]))


def hardware() -> str:
    """e.g. ``Apple M3, 8 GB unified memory`` on macOS; ``<machine>`` elsewhere."""
    if platform.system() == "Darwin":
        cpu = _run(["sysctl", "-n", "machdep.cpu.brand_string"])
        mem = _run(["sysctl", "-n", "hw.memsize"])
        if cpu and mem.isdigit():
            return f"{cpu}, {int(mem) // 2**30} GB unified memory"
    return platform.machine() or "unknown"


def torch_version() -> str | None:
    try:
        import torch
    except ImportError:
        return None
    return str(torch.__version__)


def environment(sha: str | None = None) -> Environment:
    return Environment(
        hardware=hardware(),
        os=f"{platform.system()} {platform.release()} {platform.machine()}",
        python=platform.python_version(),
        torch=torch_version(),
        git_sha=sha or git_sha(),
        git_dirty=git_dirty(),
    )


def run_id(prefix: str, sha: str | None = None) -> str:
    """``<prefix>-<UTC timestamp>-<sha7>`` (the report directory name)."""
    return f"{prefix}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{(sha or git_sha())[:7]}"


def write_report(report: EvaluationReport, reports_dir: Path = REPORTS_DIR) -> Path:
    out = reports_dir / report.run_id
    out.mkdir(parents=True, exist_ok=False)
    (out / "report.json").write_text(report.model_dump_json(indent=1) + "\n")
    (out / "report.md").write_text(render_markdown(report))
    return out


def seed_everything(seed: int) -> None:
    random.seed(seed)
    try:
        import numpy as np
    except ImportError:  # pragma: no cover
        pass
    else:
        np.random.seed(seed)
    try:
        import torch
    except ImportError:  # pragma: no cover
        return
    torch.manual_seed(seed)


def dump_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n")
