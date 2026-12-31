# ruff: noqa: E501
"""Markdown rendering of an :class:`EvaluationReport` (aggregates only, no text)."""

from __future__ import annotations

import json
from typing import Any

from devasya_ml.evaluation.metrics import METRIC_NAMES
from devasya_ml.evaluation.report import BenchmarkSize, EvaluationReport, ModeReport

_HEADLINE = ("recall@5", "recall@10", "mrr@10", "ndcg@10", "precision@5", "precision@10")
_TRAINING_TITLES = {
    "reranker_training": "Reranker fine-tuning",
    "embedding_training": "Embedding fine-tuning",
    "classifier_training": "Classifier fine-tuning",
}


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return [*lines, ""]


def _f(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}"


def _modes_table(modes: tuple[ModeReport, ...]) -> list[str]:
    rows = [
        [
            m.name,
            *[_f(m.overall.get(name, 0.0)) for name in _HEADLINE],
            _f(m.latency.p50_ms, 1),
            _f(m.latency.p95_ms, 1),
        ]
        for m in modes
    ]
    return _table(["mode", *_HEADLINE, "p50 ms", "p95 ms"], rows)


def _by_type(modes: tuple[ModeReport, ...], metric: str) -> list[str]:
    types = sorted({t for m in modes for t in m.by_type})
    rows = [
        [t, *[_f(m.by_type.get(t, {}).get(metric, float("nan"))) for m in modes]] for t in types
    ]
    return _table(["query type", *[m.name for m in modes]], rows)


def _bench(sizes: tuple[BenchmarkSize, ...]) -> list[str]:
    out: list[str] = []
    rows = [
        [
            str(b.blocks),
            str(b.pages),
            _f(b.index_seconds, 1),
            _f(b.embedding_blocks_per_second, 1),
            _f(b.blocks_table_bytes / 1e6, 2),
            _f(b.block_embeddings_table_bytes / 1e6, 2),
            _f(b.block_embeddings_index_bytes / 1e6, 2),
            _f(b.rss_mb_peak, 0),
        ]
        for b in sizes
    ]
    out += _table(
        [
            "blocks",
            "pages",
            "index s",
            "embed blocks/s",
            "blocks MB",
            "embeddings MB",
            "embedding idx MB",
            "peak RSS MB",
        ],
        rows,
    )
    stages = sorted({s for b in sizes for s in b.latency})
    rows = [
        [
            s,
            *[
                f"{_f(b.latency[s].p50_ms, 1)} / {_f(b.latency[s].p95_ms, 1)}"
                if s in b.latency
                else "-"
                for b in sizes
            ],
        ]
        for s in stages
    ]
    out += ["Latency p50 / p95 in ms per query:", ""]
    out += _table(["stage", *[f"{b.blocks} blocks" for b in sizes]], rows)
    return out


def _cell(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return _f(value)
    return str(value)


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _details(details: dict[str, Any]) -> list[str]:
    """Tables for flat / two-level numeric dicts, JSON for anything else."""
    out: list[str] = []
    for key, value in details.items():
        out += [f"### {key}", ""]
        if isinstance(value, dict) and value and all(_is_number(v) for v in value.values()):
            out += _table(["key", "value"], [[str(k), _cell(v)] for k, v in value.items()])
        elif (
            isinstance(value, dict)
            and value
            and all(
                isinstance(v, dict) and all(not isinstance(x, dict | list) for x in v.values())
                for v in value.values()
            )
        ):
            columns: list[str] = []
            for row in value.values():
                columns += [c for c in row if c not in columns]
            out += _table(
                ["", *columns],
                [[str(k), *[_cell(row.get(c, "")) for c in columns]] for k, row in value.items()],
            )
        else:
            text = json.dumps(value, indent=1, sort_keys=False)
            if len(text) > 6000:
                text = text[:6000] + "\n... (truncated; see report.json)"
            out += ["```json", text, "```", ""]
    return out


def render_markdown(report: EvaluationReport) -> str:
    env, cfg = report.environment, report.config
    lines = [f"# {report.title}", ""]
    lines += [
        f"- run id: `{report.run_id}`  kind: `{report.kind}`  created: {report.created_at:%Y-%m-%d %H:%M} UTC",
        f"- git: `{env.git_sha}`{' (dirty working tree)' if env.git_dirty else ''}; "
        f"hardware: {env.hardware}; {env.os}; python {env.python}; torch {env.torch or 'n/a'}",
        f"- seed: {cfg.seed}; top_k: {cfg.top_k}; candidates: lexical {cfg.lexical_candidates}, "
        f"semantic {cfg.semantic_candidates}, rerank {cfg.rerank_candidates}; RRF k={cfg.rrf_k}",
    ]
    if report.dataset:
        d = report.dataset
        lines.append(
            f"- dataset: `{d.name}` v{d.version} ({d.split}, synthetic), {d.num_queries} queries, "
            f"{d.num_pages} pages, {d.num_blocks} blocks, sha256 `{d.content_sha256[:16]}...`"
        )
    for model in cfg.models:
        lines.append(
            f"- model {model.role}: `{model.name}` @ `{model.revision[:12]}`"
            + (f" on {model.device}" if model.device else "")
        )
    for key, value in cfg.notes.items():
        lines.append(f"- {key}: {value}")
    lines.append("")
    if report.modes:
        lines += ["## Results", "", *_modes_table(report.modes)]
        lines += ["## nDCG@10 by query type", "", *_by_type(report.modes, "ndcg@10")]
        lines += ["## Recall@10 by query type", "", *_by_type(report.modes, "recall@10")]
    if report.comparisons:
        lines += ["## Paired comparisons (95% bootstrap CI over queries)", ""]
        lines += _table(
            ["candidate vs baseline", "metric", "baseline", "candidate", "delta", "95% CI", "sig."],
            [
                [
                    f"{c.candidate} vs {c.baseline}",
                    c.metric,
                    _f(c.baseline_value),
                    _f(c.candidate_value),
                    f"{c.delta:+.3f}",
                    f"[{c.ci_low:+.3f}, {c.ci_high:+.3f}]",
                    "yes" if c.significant else "no",
                ]
                for c in report.comparisons
            ],
        )
    if report.rerank_effects:
        lines += ["## Relevant-block displacement by the reranker", ""]
        lines += _table(
            [
                "candidate vs baseline",
                "k",
                "queries",
                "up",
                "down",
                "dropped out",
                "entered",
                "queries better",
                "worse",
                "same",
            ],
            [
                [
                    f"{e.candidate} vs {e.baseline}",
                    str(e.k),
                    str(e.queries),
                    str(e.moved_up),
                    str(e.moved_down),
                    str(e.dropped_out),
                    str(e.entered),
                    str(e.improved_queries),
                    str(e.worsened_queries),
                    str(e.unchanged_queries),
                ]
                for e in report.rerank_effects
            ],
        )
    probes = [m for m in report.modes if m.abstention]
    if probes:
        lines += ["## Abstention probe (top score threshold)", ""]
        lines += _table(
            [
                "mode",
                "score",
                "threshold",
                "accuracy",
                "false abstain",
                "false answer",
                "mean top (answerable)",
                "mean top (no answer)",
            ],
            [
                [
                    m.name,
                    a.score_name,
                    _f(a.threshold, 2),
                    _f(a.accuracy),
                    _f(a.false_abstention_rate),
                    _f(a.false_answer_rate),
                    _f(a.mean_top_score_answerable, 2),
                    _f(a.mean_top_score_unanswerable, 2),
                ]
                for m in probes
                if (a := m.abstention)
            ],
        )
    if report.benchmarks:
        lines += ["## Benchmarks", "", *_bench(report.benchmarks)]
    if report.training:
        t = report.training
        lines += [f"## {_TRAINING_TITLES.get(report.kind, 'Training')}", ""]
        lines += [
            f"- ran: **{'yes' if t.ran else 'no'}** ({t.status})",
            f"- base: `{t.base_model}` @ `{t.base_revision[:12]}`",
        ]
        if t.ran:
            lines += [
                f"- examples: {t.train_examples}, epochs: {t.epochs}, "
                f"seconds: {t.seconds:.1f}, final loss: {t.final_loss}, "
                f"artifact: `{t.artifact_version}`"
            ]
        lines.append("")
    if report.summary and report.kind not in ("retrieval", "embedding", "reranker", "benchmark"):
        lines += ["## Summary", ""]
        lines += _table(["metric", "value"], [[k, _cell(v)] for k, v in report.summary.items()])
    if report.details:
        lines += ["## Details", "", *_details(report.details)]
    if report.conclusions:
        lines += ["## Conclusions", "", *[f"- {c}" for c in report.conclusions], ""]
    if report.limitations:
        lines += ["## Limitations", "", *[f"- {c}" for c in report.limitations], ""]
    lines.append(
        f"Metric definitions: {', '.join(METRIC_NAMES)}; see docs/architecture/ml-evaluation.md."
    )
    return "\n".join(lines) + "\n"
