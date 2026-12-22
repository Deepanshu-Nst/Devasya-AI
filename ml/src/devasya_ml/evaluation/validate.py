# ruff: noqa: E501
"""Dataset validation: schema-level consistency, dangling keys, duplicates, coverage."""

from __future__ import annotations

import re
from collections import Counter

from devasya_ml.evaluation.dataset import QUERY_TYPES, EvalDataset

MIN_EVAL_QUERIES = 150
MIN_NO_ANSWER = 15
_PII = (
    ("email address", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    (
        "phone number",
        re.compile(r"(?<![\d-])\+?\d{1,3}[\s.-]\(?\d{2,4}\)?[\s.-]\d{3,4}[\s.-]\d{3,4}(?![\d-])"),
    ),
)


def validate_dataset(dataset: EvalDataset) -> list[str]:
    """Return all problems found (empty list = valid)."""
    errors: list[str] = []
    page_keys = [page.key for page in dataset.pages]
    errors += [f"duplicate page key: {k}" for k, n in Counter(page_keys).items() if n > 1]
    titles = Counter(page.title for page in dataset.pages)
    errors += [f"duplicate page title: {t}" for t, n in titles.items() if n > 1]

    index: dict[str, str] = {}
    positions: dict[str, int] = {}
    for page in dataset.pages:
        for position, block in enumerate(page.blocks):
            if block.key in index:
                errors.append(f"duplicate block key: {block.key}")
            index[block.key] = block.block_type
            positions[block.key] = position
            if block.page_key != page.key:
                errors.append(f"block {block.key} does not belong to page {page.key}")
            if block.parent_key is not None:
                if block.parent_key not in positions or positions[block.parent_key] >= position:
                    errors.append(f"block {block.key}: parent {block.parent_key} missing/later")
                elif not block.parent_key.startswith(page.key + "."):
                    errors.append(f"block {block.key}: parent on another page")
            if (block.parent_key is None) != (block.depth == 0):
                errors.append(f"block {block.key}: depth {block.depth} vs parent mismatch")
            for label, pattern in _PII:
                if pattern.search(block.text):
                    errors.append(f"block {block.key}: looks like a {label}")
    block_page = {key: key.split(".", 1)[0] for key in index}

    ids = Counter(query.id for query in dataset.queries)
    errors += [f"duplicate query id: {i}" for i, n in ids.items() if n > 1]
    texts = Counter(query.text.lower() for query in dataset.queries)
    errors += [f"duplicate query text: {t[:40]}" for t, n in texts.items() if n > 1]

    for query in dataset.queries:
        where = f"query {query.id}"
        for key, grade in query.relevant_blocks.items():
            if key not in index:
                errors.append(f"{where}: dangling relevant block {key}")
            if grade not in (1, 2):
                errors.append(f"{where}: grade of {key} must be 1 or 2")
        for key in query.expected_citations:
            if key not in query.relevant_blocks:
                errors.append(f"{where}: expected citation {key} is not a relevant block")
        for page_key in query.relevant_pages:
            if page_key not in page_keys:
                errors.append(f"{where}: dangling relevant page {page_key}")
        derived = {block_page[k] for k in query.relevant_blocks if k in block_page}
        if derived != set(query.relevant_pages):
            errors.append(f"{where}: relevant_pages must equal the pages of relevant_blocks")
        if query.answerable:
            if not any(g == 2 for g in query.relevant_blocks.values()):
                errors.append(f"{where}: answerable needs a grade 2 block")
            if not query.expected_citations:
                errors.append(f"{where}: answerable needs expected citations")
        else:
            if query.relevant_blocks or query.expected_citations:
                errors.append(f"{where}: unanswerable must have no relevant blocks")
        if query.type == "no_answer" and query.answerable:
            errors.append(f"{where}: type no_answer must not be answerable")
        if query.type == "multi_page" and len(query.relevant_pages) < 2:
            errors.append(f"{where}: multi_page needs at least two relevant pages")
        if query.type == "contradiction" and len(query.relevant_blocks) < 2:
            errors.append(f"{where}: contradiction needs both the old and the new block")
        for label, pattern in _PII:
            if pattern.search(query.text):
                errors.append(f"{where}: query looks like a {label}")
    return errors


def check_eval_coverage(dataset: EvalDataset) -> list[str]:
    """Extra requirements of the published eval split."""
    errors: list[str] = []
    counts: Counter[str] = Counter(query.type for query in dataset.queries)
    if len(dataset.queries) < MIN_EVAL_QUERIES:
        errors.append(f"need >= {MIN_EVAL_QUERIES} queries, have {len(dataset.queries)}")
    for query_type in QUERY_TYPES:
        if counts[query_type] == 0:
            errors.append(f"no queries of type {query_type}")
    if counts["no_answer"] < MIN_NO_ANSWER:
        errors.append(f"need >= {MIN_NO_ANSWER} no_answer queries, have {counts['no_answer']}")
    return errors


def check_disjoint(train: EvalDataset, evaluation: EvalDataset) -> list[str]:
    """The TRAIN split must share no pages, blocks text, query ids or query texts with eval."""
    errors: list[str] = []
    errors += [
        f"shared page key: {k}"
        for k in {p.key for p in train.pages} & {p.key for p in evaluation.pages}
    ]
    errors += [
        f"shared query id: {i}"
        for i in {q.id for q in train.queries} & {q.id for q in evaluation.queries}
    ]
    errors += [
        f"shared query text: {t[:40]}"
        for t in {q.text.lower() for q in train.queries}
        & {q.text.lower() for q in evaluation.queries}
    ]
    eval_blocks = {b.text for b in evaluation.blocks()}
    shared = [b.key for b in train.blocks() if b.text in eval_blocks]
    errors += [f"train block has eval text: {k}" for k in shared]
    return errors
