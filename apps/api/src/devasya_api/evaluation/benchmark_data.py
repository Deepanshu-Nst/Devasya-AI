"""Seeded synthetic workspace generator for the scale benchmark (generated text, no PII)."""

from __future__ import annotations

import random
from collections.abc import Sequence

from devasya_ml.evaluation.dataset import EvalBlock, EvalPage

TOPICS = (
    "warehouse scheduling",
    "battery charging",
    "fleet telemetry",
    "safety inspection",
    "customer onboarding",
    "invoice approval",
    "firmware release",
    "map calibration",
    "incident review",
    "vendor contract",
    "travel booking",
    "access control",
    "capacity planning",
    "returns handling",
    "network outage",
    "training schedule",
)
SUBJECTS = (
    "the scheduler",
    "the dock controller",
    "the support team",
    "the finance desk",
    "the night shift",
    "the gateway service",
    "the quality lab",
    "the regional office",
    "the planning group",
    "the on-call engineer",
    "the mapping service",
    "the audit team",
)
VERBS = (
    "reviews",
    "approves",
    "records",
    "escalates",
    "updates",
    "archives",
    "verifies",
    "schedules",
    "rejects",
    "publishes",
    "measures",
    "reconciles",
)
OBJECTS = (
    "pending requests",
    "weekly reports",
    "calibration files",
    "access tokens",
    "delivery windows",
    "spare part orders",
    "route changes",
    "safety tickets",
    "billing exceptions",
    "configuration drafts",
    "capacity forecasts",
    "training records",
)
QUALIFIERS = (
    "within two working days",
    "before the monthly close",
    "after every release",
    "when the limit is exceeded",
    "during the quiet period",
    "for each new site",
    "unless a supervisor objects",
    "using the shared checklist",
    "in the staging area",
)
CODES = (
    "alpha",
    "bravo",
    "cobalt",
    "delta",
    "ember",
    "falcon",
    "garnet",
    "harbor",
    "indigo",
    "jasper",
)


def _sentence(rng: random.Random, topic: str, number: int) -> str:
    return (
        f"For {topic}, {rng.choice(SUBJECTS)} {rng.choice(VERBS)} {rng.choice(OBJECTS)} "
        f"{rng.choice(QUALIFIERS)}; reference {rng.choice(CODES)}-{number}."
    )


def generate_pages(total_blocks: int, seed: int, blocks_per_page: int = 10) -> list[EvalPage]:
    """Pages of heading + paragraphs + a nested list, ``total_blocks`` blocks in total."""
    rng = random.Random(seed)  # noqa: S311 - deterministic data, not security related
    pages: list[EvalPage] = []
    remaining = total_blocks
    index = 0
    while remaining > 0:
        count = min(blocks_per_page, remaining)
        topic = rng.choice(TOPICS)
        key = f"bench-{index:05d}"
        heading = f"{topic.capitalize()} notes {index}"
        blocks: list[EvalBlock] = [EvalBlock(key=f"{key}.h", block_type="heading", text=heading)]
        parent: str | None = None
        for n in range(1, count):
            block_key = f"{key}.b{n}"
            nested = n % 4 == 0 and parent is not None
            kind = "bulletListItem" if n % 3 == 0 or nested else "paragraph"
            blocks.append(
                EvalBlock(
                    key=block_key,
                    block_type=kind,
                    text=_sentence(rng, topic, index * 100 + n),
                    heading_path=(heading,),
                    depth=1 if nested else 0,
                    parent_key=parent if nested else None,
                )
            )
            if kind == "bulletListItem" and not nested:
                parent = block_key
        pages.append(
            EvalPage(
                key=key, title=f"{heading} (bench {index})", area="benchmark", blocks=tuple(blocks)
            )
        )
        remaining -= count
        index += 1
    return pages


def benchmark_queries(pages: Sequence[EvalPage], count: int, seed: int) -> list[str]:
    """Queries built from the words of random blocks: half keyword-like, half question-like."""
    rng = random.Random(seed + 1)  # noqa: S311
    blocks = [b for p in pages for b in p.blocks if b.block_type != "heading"]
    queries: list[str] = []
    for i in range(count):
        words = rng.choice(blocks).text.rstrip(".").split()
        if i % 2 == 0:
            queries.append(" ".join(words[3:9]))
        else:
            queries.append(f"who {words[3]} {' '.join(words[4:8])}?")
    return queries
