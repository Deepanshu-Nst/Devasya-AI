# ruff: noqa: E501
"""Content-type dataset: synthetic, template-disjoint splits plus a rule-labelled OOD set.

    uv run python -m devasya_ml.classification.dataset build   # (re)write v1 files
    uv run python -m devasya_ml.classification.dataset check   # regenerate and compare hashes

Files under ``ml/evaluation/datasets/content-types/v1/``: ``train.jsonl``,
``validation.jsonl``, ``test.jsonl`` (synthetic, from ``templates.py``) and ``ood.jsonl``
(pages of the synthetic Lumora workspace ``workspace-eval`` v1.0.0, labelled by the
title rules in ``OOD_RULES``; pages no rule matches are left out), plus ``manifest.json``
with sha256, counts, ``synthetic=true`` and ``contains_pii=false``.

Splits are template-disjoint: a template belongs to exactly one split (see
``templates.py``). Person names come from ``devasya_ml.fairness.names``; the name-origin
group of every example is recorded and balanced within each template.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from devasya_ml.classification.templates import LABELS, SLOTS, TEMPLATES
from devasya_ml.fairness.names import GROUPS, sample_people

DATASET_NAME = "content-types"
DATASET_VERSION = "1.0.0"
SEED = 20260701
PER_TEMPLATE = {"train": 20, "validation": 12, "test": 20}
SPLITS = ("train", "validation", "test", "ood")
Split = Literal["train", "validation", "test", "ood"]
_SLOT = re.compile(r"\{([a-z0-9]+)\}")
_ALT = re.compile(r"\[\[([^\]]+)\]\]")
MAX_OOD_CHARS = 2000


class Example(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    text: str = Field(min_length=1)
    label: str
    split: Split
    template_id: str | None = None  # synthetic splits
    source: str  # "synthetic-template" | "workspace-eval:<page key>"
    people: tuple[str, ...] = ()
    name_group: str | None = None
    rule: str | None = None  # OOD labelling rule


def template_split(index: int) -> Split:
    """Fixed split of the ``index``-th template of a label (0-2 train, 3 val, 4 test)."""
    return ("train", "train", "train", "validation", "test")[index % 5]


def template_ids(split: Split) -> list[str]:
    return [
        f"{label}-{i:02d}"
        for label in LABELS
        for i in range(len(TEMPLATES[label]))
        if template_split(i) == split
    ]


def render(template: str, rng: random.Random, group: str) -> tuple[str, tuple[str, ...]]:
    """Fill a template; returns the text and the full names it mentions."""
    people = sample_people(rng, group, 3)
    used: list[str] = []
    values: dict[str, str] = {}

    def slot(match: re.Match[str]) -> str:
        name = match.group(1)
        if name[0] in "pg" and name[1:].isdigit():
            person = people[int(name[1:]) - 1]
            if person.full not in used:
                used.append(person.full)
            return person.full if name[0] == "p" else person.given
        if name not in values:
            values[name] = rng.choice(SLOTS[name])
        return values[name]

    text = _ALT.sub(lambda m: rng.choice(m.group(1).split("|")), template)
    text = _SLOT.sub(slot, text)
    return text, tuple(used)


def generate_synthetic(seed: int = SEED) -> dict[str, list[Example]]:
    out: dict[str, list[Example]] = {"train": [], "validation": [], "test": []}
    for label in LABELS:
        for index, template in enumerate(TEMPLATES[label]):
            split = template_split(index)
            tid = f"{label}-{index:02d}"
            rng = random.Random(f"{seed}:{tid}")  # noqa: S311 - reproducible data generation
            seen: set[str] = set()
            k = 0
            attempts = 0
            while k < PER_TEMPLATE[split] and attempts < PER_TEMPLATE[split] * 20:
                attempts += 1
                group = GROUPS[(k + index) % len(GROUPS)]
                text, people = render(template, rng, group)
                if text in seen:
                    continue
                seen.add(text)
                out[split].append(
                    Example(
                        id=f"{tid}-{k:03d}",
                        text=text,
                        label=label,
                        split=split,
                        template_id=tid,
                        source="synthetic-template",
                        people=people,
                        name_group=group if people else None,
                    )
                )
                k += 1
    return out


# ------------------------------------------------------------------ OOD (workspace pages)
# (rule name, label, predicate on (title, block texts)). First match wins; order matters.
OOD_RULES: tuple[tuple[str, str, Callable[[str, list[str]], bool]], ...] = (
    ("title starts with 'Meeting notes:'", "meeting_notes", lambda t, b: t.startswith("Meeting notes:")),
    ("title starts with 'ADR ' or 'Decision log'", "decision", lambda t, b: t.startswith(("ADR ", "Decision log"))),
    ("title starts with 'Customer:'", "profile", lambda t, b: t.startswith("Customer:")),
    ("title contains 'register' or a block starts with 'Day one checklist'", "task_list",
     lambda t, b: "register" in t.lower() or any(x.startswith("Day one checklist") for x in b)),
    ("roadmap page with a 'Shipped' heading", "status_update",
     lambda t, b: t.startswith("Product roadmap") and "Shipped" in b),
    ("title names a policy, procedure, guide, runbook, specification, SLA, warranty, "
     "pricing, standards, handbook, setup or programme", "reference",
     lambda t, b: re.search(
         r"policy|procedure|guide|runbook|specification|sla\b|warranty|pricing|standards|"
         r"handbook|setup|programme|brand|shipping|retention",
         t.lower()) is not None),
)  # fmt: skip


def generate_ood() -> list[Example]:
    from devasya_ml.evaluation.dataset import load_split as load_workspace

    examples: list[Example] = []
    for split in ("train", "eval"):
        dataset = load_workspace(split)
        for page in dataset.pages:
            blocks = [b.text for b in page.blocks]
            for rule, label, predicate in OOD_RULES:
                if predicate(page.title, blocks):
                    text = "\n".join([page.title, *blocks])[:MAX_OOD_CHARS]
                    examples.append(
                        Example(
                            id=f"ood-{page.key}",
                            text=text,
                            label=label,
                            split="ood",
                            source=f"workspace-eval:{page.key}",
                            rule=rule,
                        )
                    )
                    break
    return sorted(examples, key=lambda e: e.id)


# ------------------------------------------------------------------ files and manifest
def default_dir() -> Path:
    return Path(__file__).resolve().parents[3] / "evaluation" / "datasets" / DATASET_NAME / "v1"


def _jsonl(examples: list[Example]) -> bytes:
    lines = [
        json.dumps(e.model_dump(mode="json"), sort_keys=True, ensure_ascii=False) for e in examples
    ]
    return ("\n".join(lines) + "\n").encode()


def generate_all(seed: int = SEED) -> dict[str, list[Example]]:
    return {**generate_synthetic(seed), "ood": generate_ood()}


def manifest(data: dict[str, list[Example]], seed: int = SEED) -> dict[str, object]:
    files = {}
    for split in SPLITS:
        examples = data[split]
        files[split] = {
            "file": f"{split}.jsonl",
            "sha256": hashlib.sha256(_jsonl(examples)).hexdigest(),
            "examples": len(examples),
            "by_label": dict(sorted(Counter(e.label for e in examples).items())),
            "templates": sorted({e.template_id for e in examples if e.template_id}),
            "by_name_group": dict(
                sorted(Counter(e.name_group for e in examples if e.name_group).items())
            ),
        }
    return {
        "name": DATASET_NAME,
        "version": DATASET_VERSION,
        "labels": list(LABELS),
        "seed": seed,
        "per_template": PER_TEMPLATE,
        "synthetic": True,
        "contains_pii": False,
        "description": (
            "Synthetic page-like texts for 8 content types, generated from templates with a "
            "fixed seed; splits are template-disjoint. ood.jsonl holds pages of the synthetic "
            "Lumora workspace (workspace-eval v1.0.0) labelled by title rules. Person names are "
            "synthetic (devasya_ml.fairness.names); no real people or contact data."
        ),
        "ood_rules": [{"rule": r, "label": label} for r, label, _ in OOD_RULES],
        "splits": files,
    }


def build(directory: Path) -> dict[str, object]:
    data = generate_all()
    problems = validate(data)
    if problems:
        raise SystemExit("dataset invalid:\n" + "\n".join(problems))
    directory.mkdir(parents=True, exist_ok=True)
    for split in SPLITS:
        (directory / f"{split}.jsonl").write_bytes(_jsonl(data[split]))
    meta = manifest(data)
    (directory / "manifest.json").write_text(json.dumps(meta, indent=1) + "\n")
    return meta


_PII = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.-]+|\+?\d{1,3}[\s.-]\(?\d{2,4}\)?[\s.-]\d{3,4}[\s.-]\d{3,4}"
)


def validate(data: dict[str, list[Example]]) -> list[str]:
    problems: list[str] = []
    templates = {s: {e.template_id for e in data[s]} for s in ("train", "validation", "test")}
    for a, b in (("train", "validation"), ("train", "test"), ("validation", "test")):
        if templates[a] & templates[b]:
            problems.append(f"templates shared between {a} and {b}")
    texts = {s: {e.text for e in data[s]} for s in SPLITS}
    for a, b in (("train", "validation"), ("train", "test"), ("validation", "test")):
        if texts[a] & texts[b]:
            problems.append(f"identical texts in {a} and {b}")
    for split in ("train", "validation", "test"):
        labels = {e.label for e in data[split]}
        if labels != set(LABELS):
            problems.append(f"{split} misses labels {sorted(set(LABELS) - labels)}")
    ids = Counter(e.id for s in SPLITS for e in data[s])
    problems += [f"duplicate id {i}" for i, n in ids.items() if n > 1]
    for split in SPLITS:
        for e in data[split]:
            if e.label not in LABELS:
                problems.append(f"{e.id}: unknown label {e.label}")
            if _PII.search(e.text):
                problems.append(f"{e.id}: looks like contact data")
    return problems


def load(split: Split, directory: Path | None = None) -> list[Example]:
    """Load one split, verifying its sha256 against the manifest."""
    directory = directory or default_dir()
    meta = json.loads((directory / "manifest.json").read_text())
    entry = meta["splits"][split]
    raw = (directory / entry["file"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise ValueError(f"{entry['file']}: sha256 does not match the manifest")
    return [Example.model_validate_json(line) for line in raw.decode().splitlines() if line]


def manifest_sha256(directory: Path | None = None) -> str:
    return hashlib.sha256(((directory or default_dir()) / "manifest.json").read_bytes()).hexdigest()


def check(directory: Path) -> list[str]:
    """Files match the manifest and a fresh generation reproduces them byte for byte."""
    problems: list[str] = []
    meta = json.loads((directory / "manifest.json").read_text())
    data = generate_all(meta["seed"])
    expected = manifest(data, meta["seed"])
    for split in SPLITS:
        try:
            load(split, directory)  # type: ignore[arg-type]
        except (OSError, ValueError) as exc:
            problems.append(str(exc))
        if expected["splits"][split]["sha256"] != meta["splits"][split]["sha256"]:  # type: ignore[index]
            problems.append(f"{split}: regeneration differs from the stored file")
    return problems + validate(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m devasya_ml.classification.dataset")
    parser.add_argument("command", choices=["build", "check"])
    parser.add_argument("--dir", type=Path, default=default_dir())
    args = parser.parse_args(argv)
    if args.command == "build":
        meta = build(args.dir)
        splits = meta["splits"]
        assert isinstance(splits, dict)
        print(json.dumps({s: splits[s]["examples"] for s in SPLITS}))
        return 0
    problems = check(args.dir)
    print("ok" if not problems else "\n".join(problems))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
