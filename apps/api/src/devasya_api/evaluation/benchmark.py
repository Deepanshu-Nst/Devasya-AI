"""Scale benchmark at 100 / 1,000 / 10,000 generated blocks.

The parent process provisions a fresh scratch database per size, runs a child process per size
(so the peak RSS belongs to that size alone) and assembles one report. Child mode
(``--single``) seeds, indexes with the real worker code and measures retrieval latency.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from devasya_ml._device import DeviceChoice
from devasya_ml.embeddings import DEFAULT_EMBEDDING_MODEL
from devasya_ml.evaluation.latency import summarize_latency
from devasya_ml.evaluation.metrics import mean
from devasya_ml.evaluation.report import BenchmarkSize, EvaluationReport, RunConfig
from devasya_ml.reranking.cross_encoder import DEFAULT_RERANKER_MODEL
from sqlalchemy import make_url, text

from devasya_api.core.config import get_settings
from devasya_api.db.rls import set_request_context
from devasya_api.evaluation import models as m
from devasya_api.evaluation.artifacts import make_run_id, write_report
from devasya_api.evaluation.benchmark_data import benchmark_queries, generate_pages
from devasya_api.evaluation.infra import (
    REPO_ROOT,
    current_rss_mb,
    environment,
    make_engines,
    peak_rss_mb,
)
from devasya_api.evaluation.retrieval_eval import eval_settings
from devasya_api.evaluation.seed import count_rows, index_workspace, seed_pages
from devasya_api.evaluation.systems import QueryRun, SystemSpec
from devasya_api.retrieval import retrieve

logger = logging.getLogger("devasya_api.evaluation")
DEFAULT_SIZES = (100, 1000, 10000)
QUERIES = 60


def add_benchmark_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--sizes", default=",".join(map(str, DEFAULT_SIZES)))
    p.add_argument("--database", default="devasya_tmp_bench")
    p.add_argument("--device", default="cpu", choices=["cpu", "mps", "cuda", "auto"])
    p.add_argument("--seed", type=int, default=1234)
    p.add_argument("--reports-dir", type=Path, default=None)
    p.add_argument("--single", type=int, default=None, help="child mode: one size")
    p.add_argument("--partial-out", type=Path, default=None)
    p.add_argument("--keep-database", action="store_true")


def _run(args: list[str], cwd: Path, env: dict[str, str] | None = None) -> None:
    subprocess.run(args, cwd=cwd, env=env, check=True)  # noqa: S603


def _provision(database: str) -> None:
    script = str(REPO_ROOT / "scripts" / "scratch-db.sh")
    _run([script, "drop", database], REPO_ROOT)
    _run([script, "create", database], REPO_ROOT)
    url = make_url(get_settings().migration_database_url.get_secret_value())
    env = {
        **os.environ,
        "MIGRATION_DATABASE_URL": url.set(database=database).render_as_string(hide_password=False),
    }
    _run(["uv", "run", "alembic", "upgrade", "head"], REPO_ROOT / "apps" / "api", env)


async def _measure(size: int, args: argparse.Namespace) -> BenchmarkSize:
    device: DeviceChoice = args.device
    settings = eval_settings()
    engines = make_engines(settings, args.database)
    pages = generate_pages(size, args.seed)
    seeded = await seed_pages(engines, pages, label=f"bench:{args.seed}:{size}")
    load: dict[str, float] = {}
    loaded = m.make_embedder(m.EMBEDDING_SPECS["bge-small"], device=device)
    started = time.perf_counter()
    await loaded.embedder.load()
    load["embedding"] = round(time.perf_counter() - started, 2)
    reranker, _ = m.make_reranker(DEFAULT_RERANKER_MODEL, device=device)
    started = time.perf_counter()
    await reranker.load()
    load["reranker"] = round(time.perf_counter() - started, 2)

    stats = await index_workspace(engines, loaded.embedder, settings, seeded)
    blocks, embedded = await count_rows(engines, seeded.workspace_id, loaded.embedder.model_key)
    if blocks != size or embedded != size:
        raise RuntimeError(f"expected {size} blocks and embeddings, found {blocks}/{embedded}")
    rss_after_index = current_rss_mb()
    async with engines.worker.connect() as conn:
        # Analyze so the planner sees the real table sizes (autovacuum is not instant).
        sizes = (
            await conn.execute(
                text(
                    "SELECT pg_relation_size('blocks'), pg_relation_size('block_embeddings'), "
                    "pg_indexes_size('block_embeddings'), pg_indexes_size('blocks')"
                )
            )
        ).one()

    queries = benchmark_queries(pages, QUERIES, args.seed)
    specs = {
        "lexical": SystemSpec("lexical", "", "lexical"),
        "semantic": SystemSpec("semantic", "", "semantic"),
        "hybrid": SystemSpec("hybrid", "", "hybrid"),
        "hybrid+rerank": SystemSpec("hybrid+rerank", "", "hybrid", rerank=True),
    }
    latency = {}
    candidates: dict[str, float] = {}
    stage: dict[str, list[float]] = {"embed_query": [], "rerank_stage": []}
    sessions = engines.app_sessions()
    for name, spec in specs.items():
        runs: list[QueryRun] = []
        for index, query in enumerate([queries[0], *queries]):  # first one warms up
            async with sessions() as session, session.begin():
                await set_request_context(session, seeded.user_id)
                begun = time.perf_counter()
                result = await retrieve(
                    session,
                    user_id=seeded.user_id,
                    workspace_id=seeded.workspace_id,
                    query=query,
                    top_k=10,
                    mode=spec.mode,
                    rerank=spec.rerank,
                    embedder=loaded.embedder if spec.mode != "lexical" else None,
                    reranker=reranker if spec.rerank else None,
                    settings=settings,
                )
                elapsed = (time.perf_counter() - begun) * 1000
            if index == 0:
                continue
            runs.append(
                QueryRun(
                    query,
                    [],
                    None,
                    elapsed,
                    result.lexical_candidates,
                    result.semantic_candidates,
                    result.fused_candidates,
                    result.reranked,
                    dict(result.timings_ms),
                )
            )
            if name == "hybrid+rerank":
                stage["rerank_stage"].append(result.timings_ms["rerank"])
            if name == "semantic":
                stage["embed_query"].append(result.timings_ms["embed_query"])
        latency[name] = summarize_latency([r.latency_ms for r in runs])
        if name == "hybrid":
            candidates = {
                "lexical": mean([float(r.lexical_candidates) for r in runs]),
                "semantic": mean([float(r.semantic_candidates) for r in runs]),
                "fused": mean([float(r.fused_candidates) for r in runs]),
            }
        if name == "hybrid+rerank":
            candidates["reranked"] = mean([float(r.reranked) for r in runs]) * min(
                settings.retrieval_rerank_candidates, candidates.get("fused", 0)
            )
    latency["embed_query (stage)"] = summarize_latency(stage["embed_query"])
    latency["rerank (stage)"] = summarize_latency(stage["rerank_stage"])
    await engines.dispose()
    return BenchmarkSize(
        blocks=size,
        pages=len(pages),
        seed_seconds=round(seeded.seed_seconds, 2),
        index_seconds=round(stats.seconds, 2),
        embed_seconds=round(stats.embed_seconds, 2),
        embedding_blocks_per_second=round(stats.embedding_blocks_per_second, 1),
        model_load_seconds=load,
        latency=latency,
        candidates={k: round(v, 1) for k, v in candidates.items()},
        blocks_table_bytes=int(sizes[0]),
        block_embeddings_table_bytes=int(sizes[1]),
        block_embeddings_index_bytes=int(sizes[2]),
        blocks_index_bytes=int(sizes[3]),
        rss_mb_after_index=rss_after_index,
        rss_mb_peak=peak_rss_mb(),
    )


def run_benchmark_command(args: argparse.Namespace) -> None:
    if args.single is not None:
        result = asyncio.run(_measure(args.single, args))
        args.partial_out.write_text(result.model_dump_json())
        return
    sizes = [int(s) for s in args.sizes.split(",")]
    results: list[BenchmarkSize] = []
    used_device = args.device
    with tempfile.TemporaryDirectory() as tmp:
        for size in sizes:
            logger.info("benchmark %d blocks: provisioning %s", size, args.database)
            _provision(args.database)
            out = Path(tmp) / f"{size}.json"
            _run(
                [
                    sys.executable,
                    "-m",
                    "devasya_api.evaluation",
                    "benchmark",
                    "--single",
                    str(size),
                    "--database",
                    args.database,
                    "--device",
                    args.device,
                    "--seed",
                    str(args.seed),
                    "--partial-out",
                    str(out),
                ],
                REPO_ROOT / "apps" / "api",
            )
            results.append(BenchmarkSize.model_validate(json.loads(out.read_text())))
    if not args.keep_database:
        _run([str(REPO_ROOT / "scripts" / "scratch-db.sh"), "drop", args.database], REPO_ROOT)
    settings = eval_settings()
    env = environment()
    report = EvaluationReport(
        run_id=make_run_id("benchmark", env.git_sha),
        kind="benchmark",
        created_at=datetime.now(UTC),
        title="Retrieval benchmark: 100 / 1,000 / 10,000 generated blocks",
        config=RunConfig(
            seed=args.seed,
            top_k=10,
            lexical_candidates=settings.retrieval_lexical_candidates,
            semantic_candidates=settings.retrieval_semantic_candidates,
            rrf_k=settings.retrieval_rrf_k,
            rerank_candidates=settings.retrieval_rerank_candidates,
            notes={
                "device": used_device,
                "queries_per_stage": str(QUERIES),
                "embedding_model": DEFAULT_EMBEDDING_MODEL.model_key,
                "reranker_model": DEFAULT_RERANKER_MODEL.model_key,
                "data": "generated text from a fixed vocabulary, 10 blocks per page",
            },
        ),
        environment=env,
        benchmarks=tuple(results),
        summary={f"hybrid_p95_ms_{r.blocks}": r.latency["hybrid"].p95_ms for r in results},
        limitations=(
            "Generated text is repetitive and unlike real documents; vector search recall is not "
            "measured here, only cost.",
            "Single process, one query at a time, local Postgres in Docker; no concurrency.",
        ),
    )
    reports_dir = args.reports_dir or get_settings().eval_reports_dir
    print(write_report(report, reports_dir))
