"""CLI: ``uv run python -m devasya_api.evaluation <command>``.

Commands: ``retrieval``, ``embedding``, ``reranker``, ``all`` (the three, one seeded
database), ``benchmark``. Evaluations run only against ``devasya_tmp_*`` scratch databases.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path

from devasya_ml._device import DeviceChoice
from devasya_ml.evaluation.report import EvaluationReport

from devasya_api.core.config import get_settings
from devasya_api.evaluation import retrieval_eval as ev
from devasya_api.evaluation.artifacts import write_report
from devasya_api.evaluation.benchmark import add_benchmark_arguments, run_benchmark_command


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m devasya_api.evaluation", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("retrieval", "embedding", "reranker", "all"):
        p = sub.add_parser(name)
        p.add_argument("--database", default="devasya_tmp_eval")
        p.add_argument("--device", default="cpu", choices=["cpu", "mps", "cuda", "auto"])
        p.add_argument("--seed", type=int, default=1234)
        p.add_argument("--reports-dir", type=Path, default=None)
        if name in ("reranker", "all"):
            p.add_argument(
                "--finetuned",
                type=Path,
                default=None,
                help="directory of a fine-tuned reranker artifact to include",
            )
    add_benchmark_arguments(sub.add_parser("benchmark"))
    return parser


async def _evaluate(args: argparse.Namespace) -> list[EvaluationReport]:
    device: DeviceChoice = args.device
    wanted = {
        "retrieval": ["retrieval"],
        "embedding": ["embedding"],
        "reranker": ["reranker"],
        "all": ["retrieval", "embedding", "reranker"],
    }[args.command]
    embeddings = ["bge-small"] + (["all-minilm"] if "embedding" in wanted else [])
    ctx = await ev.prepare(args.database, device=device, seed=args.seed, embeddings=embeddings)
    reports: list[EvaluationReport] = []
    try:
        if "retrieval" in wanted:
            reports.append(await ev.retrieval_report(ctx))
        if "embedding" in wanted:
            reports.append(await ev.embedding_report(ctx))
        if "reranker" in wanted:
            reports.append(
                await ev.reranker_report(ctx, finetuned=getattr(args, "finetuned", None))
            )
    finally:
        await ctx.engines.dispose()
    return reports


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("sqlalchemy").setLevel(logging.WARNING)
    args = _parser().parse_args()
    if args.command == "benchmark":
        run_benchmark_command(args)
        return
    reports_dir = args.reports_dir or get_settings().eval_reports_dir
    for report in asyncio.run(_evaluate(args)):
        print(write_report(report, reports_dir))


if __name__ == "__main__":
    main()
